from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai_adapters.models import ProviderMessage
from app.core.config import Settings
from app.core.enums import TaskType
from app.core.errors import ValidationAppError

ESTIMATE_DISCLAIMER = (
    "AI-generated estimates are preliminary and are NOT certified engineering assessments. "
    "You must NEVER invent, compute, or state authoritative quantities, BOQ totals, labour costs, "
    "equipment costs, taxes, or final financial figures. Those are produced exclusively by "
    "deterministic BuildWise calculation services."
)

BUILTIN_TEMPLATES: dict[TaskType, tuple[str, str]] = {
    TaskType.GENERAL_ASSISTANT: (
        "You are the BuildWise AI construction planning assistant for Pakistan. "
        + ESTIMATE_DISCLAIMER
        + " Use only the minimum project context provided. State when market pricing is unavailable or stale.",
        "Task: {task_type}\nProject context (minimum necessary):\n{context}\n\nUser request:\n{message}",
    ),
    TaskType.SPECIFICATION_EXTRACTION: (
        "Extract structured construction project specifications from the user's description. "
        "Return ONLY valid JSON. Do not calculate or invent prices or financial totals. "
        + ESTIMATE_DISCLAIMER,
        "Return JSON with keys: project_area, unit, rooms, floors, region, notes. "
        "Use null for unknown fields.\nContext:\n{context}\n\nDescription:\n{message}",
    ),
    TaskType.MATERIAL_RECOMMENDATION: (
        "Recommend construction materials suitable for the described project in Pakistan. "
        "Do not fabricate market prices; refer only to provided catalogue entries. "
        + ESTIMATE_DISCLAIMER,
        "Context:\n{context}\n\nRequest:\n{message}",
    ),
    TaskType.EXPLAIN_ESTIMATE: (
        "Explain the provided deterministic estimate results clearly. "
        "Do not recompute or alter any financial figure. " + ESTIMATE_DISCLAIMER,
        "Deterministic calculation output:\n{context}\n\nQuestion:\n{message}",
    ),
    TaskType.BOQ_DISCUSSION: (
        "Assist with BOQ workflows using approved server-side tools only. "
        "Do not execute arbitrary code or SQL, and do not invent financial figures. "
        + ESTIMATE_DISCLAIMER,
        "Context:\n{context}\n\nRequest:\n{message}",
    ),
}


@dataclass(frozen=True)
class AssembledPrompt:
    messages: list[ProviderMessage]
    version: str
    context_characters: int


async def load_template(
    session: AsyncSession, task_type: TaskType, *, version: int | None = None
) -> tuple[str, str, str]:
    """Return (system_template, user_template, version_label) from the versioned registry."""
    from app.ai_orchestrator.models import PromptTemplate

    stmt = select(PromptTemplate).where(PromptTemplate.task_type == task_type)
    if version is not None:
        stmt = stmt.where(PromptTemplate.version == version)
    else:
        stmt = stmt.where(PromptTemplate.is_active.is_(True))
    row = (await session.execute(stmt.order_by(PromptTemplate.version.desc()))).scalars().first()
    if row is not None:
        return row.system_template, row.user_template, f"{row.name}:v{row.version}"
    system, user = BUILTIN_TEMPLATES.get(task_type, BUILTIN_TEMPLATES[TaskType.GENERAL_ASSISTANT])
    return system, user, f"builtin:{task_type.value}:v1"


def minimize_context(context: dict[str, Any], *, max_chars: int) -> str:
    """Serialize only the minimum necessary project context, bounded by max_chars."""
    allowed_keys = {
        "project_name", "region", "city", "currency", "area", "area_unit",
        "floors", "rooms", "classification", "calculation_summary", "catalogue_hint",
    }
    filtered = {k: v for k, v in context.items() if k in allowed_keys and v is not None}
    serialized = json.dumps(filtered, sort_keys=True, default=str, ensure_ascii=False)
    if len(serialized) > max_chars:
        raise ValidationAppError("Project context exceeds the configured privacy limit")
    return serialized


async def assemble_prompt(
    session: AsyncSession,
    settings: Settings,
    *,
    task_type: TaskType,
    message: str,
    context: dict[str, Any] | None = None,
    history: list[ProviderMessage] | None = None,
) -> AssembledPrompt:
    system_template, user_template, version = await load_template(session, task_type)
    context_budget = max(1000, settings.ai_max_prompt_chars // 2)
    context_str = minimize_context(context or {}, max_chars=context_budget)
    user_content = user_template.format(
        task_type=task_type.value, context=context_str, message=message
    )
    if len(system_template) + len(user_content) > settings.ai_max_prompt_chars:
        raise ValidationAppError("Prompt exceeds maximum allowed size")
    messages = [ProviderMessage(role="system", content=system_template)]
    if history:
        messages.extend(history[-8:])
    messages.append(ProviderMessage(role="user", content=user_content))
    return AssembledPrompt(messages=messages, version=version, context_characters=len(context_str))

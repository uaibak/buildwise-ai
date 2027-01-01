from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.enums import AIMode, ModelCapability, ProviderType, TaskType
from app.core.errors import UnsupportedCapabilityError

TASK_REQUIRED_CAPABILITIES: dict[TaskType, list[ModelCapability]] = {
    TaskType.GENERAL_ASSISTANT: [ModelCapability.TEXT_GENERATION],
    TaskType.SPECIFICATION_EXTRACTION: [
        ModelCapability.TEXT_GENERATION,
        ModelCapability.STRUCTURED_JSON,
    ],
    TaskType.MATERIAL_RECOMMENDATION: [ModelCapability.TEXT_GENERATION],
    TaskType.EXPLAIN_ESTIMATE: [ModelCapability.TEXT_GENERATION],
    TaskType.BOQ_DISCUSSION: [
        ModelCapability.TEXT_GENERATION,
        ModelCapability.TOOL_CALLING,
    ],
}


async def get_capability_map(
    session: AsyncSession, model_row_id: str
) -> dict[ModelCapability, bool]:
    from app.ai_orchestrator.models import ModelCapability as ModelCapabilityRow

    rows = (
        await session.execute(
            select(ModelCapabilityRow).where(ModelCapabilityRow.model_id == model_row_id)
        )
    ).scalars().all()
    return {row.capability: row.supported for row in rows}


async def validate_capabilities(
    session: AsyncSession,
    model_row_id: str,
    required: list[ModelCapability],
    *,
    for_streaming: bool = False,
) -> dict[ModelCapability, bool]:
    caps = await get_capability_map(session, model_row_id)
    needed = list(required)
    if for_streaming:
        needed.append(ModelCapability.STREAMING)
    missing = [cap.value for cap in needed if not caps.get(cap, False)]
    if missing:
        raise UnsupportedCapabilityError(
            "Selected model does not support required capabilities",
            details={"missing_capabilities": missing},
        )
    return caps


async def select_model(
    session: AsyncSession,
    *,
    task_type: TaskType,
    mode: AIMode,
    preferred_model_id: str | None,
    allowed_providers: list[ProviderType],
    for_streaming: bool = False,
) -> tuple[str, str]:
    """Return (model_row_id, provider_model_id) for the selected task and mode."""
    from app.ai_orchestrator.models import AIModel

    required = TASK_REQUIRED_CAPABILITIES.get(task_type, [ModelCapability.TEXT_GENERATION])
    if for_streaming:
        required = [*required, ModelCapability.STREAMING]

    stmt = select(AIModel).where(AIModel.is_enabled.is_(True))
    if mode == AIMode.MANAGED:
        stmt = stmt.where(AIModel.is_managed_available.is_(True))
    if allowed_providers:
        stmt = stmt.where(AIModel.provider_type.in_(allowed_providers))
    models = (await session.execute(stmt)).scalars().all()

    eligible: list[tuple[AIModel, dict[ModelCapability, bool]]] = []
    for model in models:
        caps = await get_capability_map(session, model.id)
        if all(caps.get(cap, False) for cap in required):
            eligible.append((model, caps))
    if not eligible:
        raise UnsupportedCapabilityError(
            "No enabled model supports the required capabilities for this task",
            details={"required_capabilities": [c.value for c in required], "mode": mode.value},
        )

    if preferred_model_id:
        for model, _ in eligible:
            if model.id == preferred_model_id or model.model_id == preferred_model_id:
                return model.id, model.model_id
    # Task routing: prefer a model with tool calling for BOQ discussions, else first eligible.
    for model, caps in eligible:
        if task_type == TaskType.BOQ_DISCUSSION and caps.get(ModelCapability.TOOL_CALLING):
            return model.id, model.model_id
    chosen = eligible[0][0]
    return chosen.id, chosen.model_id

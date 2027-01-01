from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from pydantic import BaseModel, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai_adapters.models import ToolDefinition
from app.ai_tools.confirmation import ConfirmationService
from app.core.enums import Permission
from app.core.errors import (
    ConfirmationRequiredError,
    ToolNotAllowedError,
    ValidationAppError,
)
from app.core.logging import get_logger

logger = get_logger(__name__)


@dataclass(frozen=True)
class ToolContext:
    organization_id: str
    user_id: str
    project_id: str | None
    session: AsyncSession
    permissions: frozenset[Permission]
    confirm: bool = False
    confirmation_token: str | None = None


ToolHandler = Callable[[BaseModel, ToolContext], Awaitable[dict[str, Any]]]


@dataclass(frozen=True)
class ToolSpec:
    name: str
    purpose: str
    input_schema: type[BaseModel]
    handler: ToolHandler
    state_changing: bool = False
    required_permission: Permission = Permission.AI_USE


class ToolRegistry:
    """Allowlisted, server-side AI tool execution with tenant auth and confirmation gates."""

    def __init__(self, confirmations: ConfirmationService | None = None) -> None:
        self._tools: dict[str, ToolSpec] = {}
        self._confirmations = confirmations or ConfirmationService()

    def register(self, spec: ToolSpec) -> None:
        self._tools[spec.name] = spec

    def names(self) -> list[str]:
        return sorted(self._tools)

    def definitions(self, permissions: frozenset[Permission]) -> list[ToolDefinition]:
        return [
            ToolDefinition(
                name=spec.name,
                description=spec.purpose,
                input_schema=spec.input_schema.model_json_schema(),
            )
            for spec in self._tools.values()
            if spec.required_permission in permissions
        ]

    async def execute(
        self, name: str, raw_arguments: dict[str, Any] | str, context: ToolContext
    ) -> dict[str, Any]:
        spec = self._tools.get(name)
        if spec is None:
            raise ToolNotAllowedError(f"Tool is not allowlisted: {name}")
        if spec.required_permission not in context.permissions:
            raise ToolNotAllowedError("Insufficient permissions for this tool")

        if isinstance(raw_arguments, str):
            try:
                raw_arguments = json.loads(raw_arguments or "{}")
            except json.JSONDecodeError as exc:
                raise ValidationAppError("Tool arguments must be valid JSON") from exc
        if not isinstance(raw_arguments, dict):
            raise ValidationAppError("Tool arguments must be an object")
        try:
            parsed = spec.input_schema.model_validate(raw_arguments)
        except ValidationError as exc:
            raise ValidationAppError("Invalid tool arguments", details={"errors": exc.errors()}) from exc

        if spec.state_changing and not context.confirm:
            confirmation = await self._confirmations.request(
                tool_name=name,
                organization_id=context.organization_id,
                user_id=context.user_id,
                arguments=raw_arguments,
            )
            raise ConfirmationRequiredError(
                "Explicit user confirmation is required before changing project specifications, BOQs, or quotations",
                details={"tool": name, "confirmation_id": confirmation.token},
            )
        if spec.state_changing:
            await self._confirmations.verify(
                token=context.confirmation_token,
                tool_name=name,
                organization_id=context.organization_id,
                user_id=context.user_id,
                arguments=raw_arguments,
            )

        logger.info(
            "ai_tool_executed",
            tool=name,
            organization_id=context.organization_id,
            user_id=context.user_id,
            project_id=context.project_id,
            state_changing=spec.state_changing,
        )
        return await spec.handler(parsed, context)

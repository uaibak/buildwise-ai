from __future__ import annotations

import asyncio
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai_adapters.base import BaseProviderAdapter
from app.ai_adapters.models import (
    ConnectionConfig,
    NormalizedProviderError,
    ProviderMessage,
    ProviderRequest,
    ProviderResponse,
    StreamEvent,
    StreamEventType,
)
from app.ai_adapters.registry import ProviderRegistry
from app.ai_orchestrator.capabilities import TASK_REQUIRED_CAPABILITIES, select_model, validate_capabilities
from app.ai_orchestrator.credentials import CredentialResolver, validate_managed_entitlement
from app.ai_orchestrator.models import AIModel, AIRequestRecord
from app.ai_orchestrator.mode_resolver import resolve_ai_mode
from app.ai_orchestrator.preferences import PreferenceService, parse_org_policies
from app.ai_orchestrator.prompts import assemble_prompt
from app.ai_orchestrator.schemas import AIRequestCreate, AIRequestResponse
from app.ai_orchestrator.structured import generate_structured_with_one_repair
from app.ai_tools.registry import ToolRegistry
from app.ai_usage.health import ProviderHealthMonitor
from app.ai_usage.models import AIUsageRecord
from app.ai_usage.pricing import estimate_usage_cost_usd, require_affordable_projection
from app.core.config import Settings
from app.core.encryption import EncryptionService
from app.core.enums import (
    AIMode,
    ErrorCode,
    EstimateClassification,
    Permission,
    ProviderType,
    RequestStatus,
    TaskType,
)
from app.core.errors import (
    AppError,
    ProviderError,
    ConfirmationRequiredError,
    TenantAccessError,
    ToolNotAllowedError,
)
from app.core.logging import get_logger, redact_object
from app.db.audit import AuditService
from app.organizations.models import Organization
from app.projects.models import Project

logger = get_logger(__name__)


class SpecificationExtractionOutput(BaseModel):
    project_area: float | None = None
    unit: str | None = None
    rooms: int | None = None
    floors: int | None = None
    region: str | None = None
    notes: str | None = Field(default=None, max_length=1000)


STRUCTURED_SCHEMAS: dict[str, type[BaseModel]] = {
    "SpecificationExtractionOutput": SpecificationExtractionOutput,
}

_RETRYABLE_CODES = frozenset({
    ErrorCode.PROVIDER_RATE_LIMITED,
    ErrorCode.PROVIDER_TIMEOUT,
    ErrorCode.PROVIDER_UNAVAILABLE,
})


@dataclass
class PreparedInvocation:
    request_id: str
    trace_id: str
    correlation_id: str
    user_id: str
    organization_id: str
    project_id: str | None
    task_type: TaskType
    mode: AIMode
    provider_type: Any
    model_row: AIModel
    provider_model_id: str
    adapter: BaseProviderAdapter
    credentials: ConnectionConfig
    prompt_messages: list[ProviderMessage]
    prompt_version: str
    tool_definitions: list[Any]
    permissions: frozenset[Permission]
    third_party_disclosed: bool
    structured_schema: type[BaseModel] | None
    confirm_tools: bool = False
    confirmation_token: str | None = None
    started_at: float = 0.0


def _normalized_error_dict(error: Exception) -> dict[str, Any]:
    if isinstance(error, ProviderError):
        return redact_object({
            "code": error.code.value,
            "message": error.message,
            "provider": error.details.get("provider"),
            "upstream_status": error.details.get("upstream_status"),
        })
    if isinstance(error, AppError):
        return redact_object({"code": error.code.value, "message": error.message})
    return {"code": ErrorCode.PROVIDER_RESPONSE_INVALID.value, "message": "Unexpected internal error"}


def _estimated_cost(model: AIModel, usage: Any) -> Decimal:
    return estimate_usage_cost_usd(
        model, prompt_tokens=usage.prompt_tokens, completion_tokens=usage.completion_tokens
    )


class AIOrchestrator:
    """Single centralized AI orchestration pipeline for BYOAI and Managed AI."""

    def __init__(
        self,
        *,
        settings: Settings,
        session: AsyncSession,
        encryption: EncryptionService,
        registry: ProviderRegistry,
        tools: ToolRegistry,
        audit: AuditService,
        health: ProviderHealthMonitor | None = None,
    ) -> None:
        self._settings = settings
        self._session = session
        self._encryption = encryption
        self._registry = registry
        self._tools = tools
        self._audit = audit
        self._health = health
        self._credentials = CredentialResolver(settings, encryption)

    async def _verify_tenant_and_project(
        self, *, organization_id: str, user_id: str, project_id: str | None
    ) -> dict[str, Any]:
        from app.organizations.models import OrganizationMember

        org = await self._session.get(Organization, organization_id)
        if org is None or not org.is_active:
            raise TenantAccessError("Organization not found or inactive")
        member = (
            await self._session.execute(
                select(OrganizationMember).where(
                    OrganizationMember.organization_id == organization_id,
                    OrganizationMember.user_id == user_id,
                    OrganizationMember.is_active.is_(True),
                )
            )
        ).scalars().first()
        if member is None:
            raise TenantAccessError("User is not an active member of this organization")
        context: dict[str, Any] = {}
        if project_id:
            project = await self._session.get(Project, project_id)
            if project is None or project.organization_id != organization_id:
                raise TenantAccessError("Project does not belong to this organization")
            context = {
                "project_name": project.name,
                "region": project.region,
                "currency": project.currency,
            }
        return context

    async def _prepare(
        self,
        payload: AIRequestCreate,
        *,
        user_id: str,
        organization_id: str,
        permissions: frozenset[Permission],
        correlation_id: str,
        for_streaming: bool = False,
    ) -> PreparedInvocation:
        request_id = str(uuid.uuid4())
        trace_id = uuid.uuid4().hex
        started = time.perf_counter()

        project_context = await self._verify_tenant_and_project(
            organization_id=organization_id, user_id=user_id, project_id=payload.project_id
        )
        org = await self._session.get(Organization, organization_id)
        assert org is not None
        allowed_modes, allowed_providers = parse_org_policies(org)

        prefs = await PreferenceService(self._session).get_effective(
            organization_id=organization_id, user_id=user_id, project_id=payload.project_id
        )
        mode_result = resolve_ai_mode(
            current_mode=prefs.mode,
            requested_mode=payload.mode,
            allowed_modes=allowed_modes,
            explicit_mode_switch_consent=payload.explicit_mode_switch_consent,
            require_switch_confirmation=prefs.require_mode_switch_confirmation,
        )
        mode = mode_result.mode
        if payload.third_party_disclosure_ack is False and mode == AIMode.BYOAI:
            from app.core.errors import ValidationAppError
            raise ValidationAppError(
                "BYOAI transmits minimum project context to your selected third-party provider"
            )
        third_party_disclosed = mode == AIMode.BYOAI

        preferred_model = payload.model_id or prefs.model_id
        model_row_id, provider_model_id = await select_model(
            self._session,
            task_type=payload.task_type,
            mode=mode,
            preferred_model_id=preferred_model,
            allowed_providers=allowed_providers,
            for_streaming=for_streaming,
        )
        model_row = await self._session.get(AIModel, model_row_id)
        assert model_row is not None
        required_caps = list(TASK_REQUIRED_CAPABILITIES.get(payload.task_type, []))
        await validate_capabilities(
            self._session,
            model_row.id,
            required_caps,
            for_streaming=for_streaming,
        )
        adapter = self._registry.get_adapter(model_row.provider_type)
        if self._health is not None:
            await self._health.allow_request(model_row.model_id)

        prompt = await assemble_prompt(
            self._session,
            self._settings,
            task_type=payload.task_type,
            message=payload.message,
            context=project_context,
        )
        prompt_chars = sum(len(m.content) for m in prompt.messages)

        # Strict mode-scoped credential resolution. No fallback in either direction.
        if mode == AIMode.BYOAI:
            credentials = await self._credentials.resolve_byoai(
                self._session,
                organization_id=organization_id,
                user_id=user_id,
                provider_type=model_row.provider_type,
                connection_id=prefs.provider_connection_id,
            )
        else:
            quota = await validate_managed_entitlement(self._session, organization_id=organization_id)
            require_affordable_projection(
                model_row, prompt_chars=prompt_chars, settings=self._settings, quota=quota
            )
            credentials = await self._credentials.resolve_managed(provider_type=model_row.provider_type)
        tool_definitions = self._tools.definitions(permissions) if permissions else []
        schema = STRUCTURED_SCHEMAS.get(payload.structured_schema_name or "")

        return PreparedInvocation(
            request_id=request_id,
            trace_id=trace_id,
            correlation_id=correlation_id,
            user_id=user_id,
            organization_id=organization_id,
            project_id=payload.project_id,
            task_type=payload.task_type,
            mode=mode,
            provider_type=model_row.provider_type,
            model_row=model_row,
            provider_model_id=provider_model_id,
            adapter=adapter,
            credentials=credentials,
            prompt_messages=prompt.messages,
            prompt_version=prompt.version,
            tool_definitions=tool_definitions,
            permissions=permissions,
            third_party_disclosed=third_party_disclosed,
            structured_schema=schema,
            confirm_tools=payload.confirm_tools,
            confirmation_token=payload.confirmation_id,
            started_at=started,
        )

    async def _invoke_with_retry(
        self, adapter: BaseProviderAdapter, request: ProviderRequest, *, model_id: str, provider_type: ProviderType
    ) -> ProviderResponse:
        max_attempts = self._settings.ai_max_retries + 1
        last_error: ProviderError | None = None
        for attempt in range(max_attempts):
            try:
                response = await adapter.generate(request)
                if self._health is not None:
                    await self._health.record_success(model_id=model_id, provider_type=provider_type)
                return response
            except ProviderError as exc:
                last_error = exc
                if self._health is not None:
                    await self._health.record_failure(
                        model_id=model_id, provider_type=provider_type, error_code=exc.code.value
                    )
                retryable = exc.code in _RETRYABLE_CODES
                if not retryable or attempt == max_attempts - 1:
                    raise
                await asyncio.sleep(min(2.0, 0.25 * (2 ** attempt)))
        assert last_error is not None
        raise last_error

    async def _execute_tools(
        self, prepared: PreparedInvocation, response: ProviderResponse
    ) -> tuple[dict[str, Any] | None, bool, str | None]:
        if not response.tool_calls:
            return None, False, None
        from app.ai_tools.registry import ToolContext

        allowed = {spec.name for spec in self._tools.definitions(prepared.permissions)}
        for call in response.tool_calls:
            if call.name not in allowed:
                raise ToolNotAllowedError(f"Model requested a non-allowlisted tool: {call.name}")
        context = ToolContext(
            organization_id=prepared.organization_id,
            user_id=prepared.user_id,
            project_id=prepared.project_id,
            session=self._session,
            permissions=prepared.permissions,
            confirm=prepared.confirm_tools,
            confirmation_token=prepared.confirmation_token,
        )
        results: list[dict[str, Any]] = []
        pending_confirmation_id: str | None = None
        for call in response.tool_calls:
            try:
                tool_result = await self._tools.execute(call.name, call.arguments_json, context)
                results.append({"tool": call.name, "status": "EXECUTED", "result": tool_result})
            except ConfirmationRequiredError as exc:
                confirmation_id = exc.details.get("confirmation_id")
                if confirmation_id:
                    pending_confirmation_id = str(confirmation_id)
                results.append({
                    "tool": call.name,
                    "status": "CONFIRMATION_REQUIRED",
                    "confirmation_id": confirmation_id,
                    "message": exc.message,
                })
        return {"tool_results": results}, pending_confirmation_id is not None, pending_confirmation_id

    async def _record(
        self,
        prepared: PreparedInvocation,
        *,
        status: RequestStatus,
        usage: Any,
        response_text: str = "",
        error: Exception | None = None,
        tool_calls: list[Any] | None = None,
    ) -> None:
        latency_ms = int((time.perf_counter() - prepared.started_at) * 1000)
        error_dict = _normalized_error_dict(error) if error else None
        record = AIRequestRecord(
            id=prepared.request_id,
            organization_id=prepared.organization_id,
            user_id=prepared.user_id,
            project_id=prepared.project_id,
            conversation_id=None,
            mode=prepared.mode,
            provider_type=prepared.provider_type,
            model_id=prepared.provider_model_id,
            task_type=prepared.task_type,
            status=status,
            latency_ms=latency_ms,
            prompt_version=prepared.prompt_version,
            trace_id=prepared.trace_id,
            correlation_id=prepared.correlation_id,
            third_party_disclosed=prepared.third_party_disclosed,
            normalized_error_json=error_dict,
        )
        self._session.add(record)
        usage_record = AIUsageRecord(
            organization_id=prepared.organization_id,
            user_id=prepared.user_id,
            request_id=prepared.request_id,
            provider_type=prepared.provider_type,
            model_id=prepared.provider_model_id,
            ai_mode=prepared.mode,
            task_type=prepared.task_type,
            prompt_tokens=usage.prompt_tokens,
            completion_tokens=usage.completion_tokens,
            total_tokens=usage.total_tokens,
            estimated_cost_usd=_estimated_cost(prepared.model_row, usage),
            latency_ms=latency_ms,
            status=status,
            normalized_error_json=error_dict,
            recorded_at=datetime.now(timezone.utc),
        )
        self._session.add(usage_record)
        if prepared.mode == AIMode.MANAGED and status == RequestStatus.SUCCEEDED:
            from datetime import date as _date

            from app.ai_usage.models import ManagedAIQuota
            from sqlalchemy import select as sa_select

            today = _date.today()
            quota_stmt = sa_select(ManagedAIQuota).where(
                ManagedAIQuota.organization_id == prepared.organization_id,
                ManagedAIQuota.is_active.is_(True),
                ManagedAIQuota.period_start <= today,
                ManagedAIQuota.period_end >= today,
            )
            if getattr(self._session.get_bind(), "dialect", None) and self._session.get_bind().dialect.name == "postgresql":
                quota_stmt = quota_stmt.with_for_update()
            quota = (await self._session.execute(quota_stmt)).scalars().first()
            if quota:
                quota.credits_used_usd += usage_record.estimated_cost_usd
                quota.tokens_used += usage.total_tokens
        await self._audit.record(
            action="ai.request.completed",
            resource_type="ai_request",
            resource_id=prepared.request_id,
            organization_id=prepared.organization_id,
            actor_user_id=prepared.user_id,
            metadata={
                "mode": prepared.mode.value,
                "provider": prepared.provider_type.value,
                "model": prepared.provider_model_id,
                "task_type": prepared.task_type.value,
                "status": status.value,
                "tokens": usage.total_tokens,
                "third_party_disclosed": prepared.third_party_disclosed,
                "error": error_dict,
                "response_excerpt": response_text[:200],
            },
            correlation_id=prepared.correlation_id,
        )
        await self._session.flush()

    async def execute(
        self,
        payload: AIRequestCreate,
        *,
        user_id: str,
        organization_id: str,
        permissions: frozenset[Permission],
        correlation_id: str,
    ) -> AIRequestResponse:
        from app.ai_adapters.models import ProviderUsage

        prepared: PreparedInvocation | None = None
        usage = ProviderUsage()
        try:
            prepared = await self._prepare(
                payload,
                user_id=user_id,
                organization_id=organization_id,
                permissions=permissions,
                correlation_id=correlation_id,
            )
            provider_request = ProviderRequest(
                connection=prepared.credentials,
                model_id=prepared.provider_model_id,
                messages=prepared.prompt_messages,
                tools=prepared.tool_definitions,
                response_format="json" if prepared.structured_schema else "text",
                correlation_id=correlation_id,
            )
            if prepared.structured_schema is not None:
                _, response, _ = await generate_structured_with_one_repair(
                    prepared.adapter, provider_request, prepared.structured_schema
                )
            else:
                response = await self._invoke_with_retry(
                    prepared.adapter, provider_request,
                    model_id=prepared.model_row.model_id,
                    provider_type=prepared.provider_type,
                )
            usage = response.usage
            tool_output, requires_confirmation, confirmation_id = await self._execute_tools(
                prepared, response
            )
            content = response.text
            if tool_output:
                content = (content + "\n" if content else "") + str(tool_output)
            await self._record(prepared, status=RequestStatus.SUCCEEDED, usage=usage, response_text=content)
            return AIRequestResponse(
                request_id=prepared.request_id,
                conversation_id=payload.conversation_id,
                mode=prepared.mode,
                provider_type=prepared.provider_type,
                model_id=prepared.provider_model_id,
                task_type=prepared.task_type,
                content=content,
                status=RequestStatus.SUCCEEDED,
                classification=EstimateClassification.PRELIMINARY,
                third_party_disclosed=prepared.third_party_disclosed,
                usage={
                    "prompt_tokens": usage.prompt_tokens,
                    "completion_tokens": usage.completion_tokens,
                    "total_tokens": usage.total_tokens,
                    "estimated_cost_usd": str(_estimated_cost(prepared.model_row, usage)),
                },
                latency_ms=int((time.perf_counter() - prepared.started_at) * 1000),
                requires_confirmation=requires_confirmation,
                pending_confirmation_id=confirmation_id,
            )
        except Exception as exc:
            if prepared is not None:
                await self._record(prepared, status=RequestStatus.FAILED, usage=usage, error=exc)
            raise

    async def stream(
        self,
        payload: AIRequestCreate,
        *,
        user_id: str,
        organization_id: str,
        permissions: frozenset[Permission],
        correlation_id: str,
    ):
        from app.ai_adapters.models import ProviderUsage

        prepared: PreparedInvocation | None = None
        usage = ProviderUsage()
        chunks: list[str] = []
        tool_calls: list[Any] = []
        try:
            prepared = await self._prepare(
                payload,
                user_id=user_id,
                organization_id=organization_id,
                permissions=permissions,
                correlation_id=correlation_id,
                for_streaming=True,
            )
            provider_request = ProviderRequest(
                connection=prepared.credentials,
                model_id=prepared.provider_model_id,
                messages=prepared.prompt_messages,
                tools=prepared.tool_definitions,
                correlation_id=correlation_id,
                stream=True,
            )
            async for event in prepared.adapter.stream(provider_request):
                if event.type == StreamEventType.TEXT_DELTA:
                    chunks.append(event.text_delta)
                    yield event
                elif event.type == StreamEventType.TOOL_CALL and event.tool_call:
                    tool_calls.append(event.tool_call)
                    yield event
                elif event.type == StreamEventType.USAGE and event.usage:
                    usage = event.usage
                elif event.type == StreamEventType.ERROR and event.error:
                    err = NormalizedProviderError.model_validate(event.error)
                    from app.ai_adapters.base import error_from_normalized
                    raise error_from_normalized(err)
                elif event.type == StreamEventType.DONE:
                    yield event
            if tool_calls:
                tool_output, requires_confirmation, confirmation_id = await self._execute_tools(
                    prepared, ProviderResponse(text="".join(chunks), usage=usage, tool_calls=tool_calls)
                )
                if requires_confirmation:
                    yield StreamEvent(
                        type=StreamEventType.CONFIRMATION,
                        data={"confirmation_id": confirmation_id, "status": "CONFIRMATION_REQUIRED"},
                    )
                elif tool_output:
                    yield StreamEvent(type=StreamEventType.TOOL_RESULT, data=tool_output)
            if self._health is not None:
                await self._health.record_success(
                    model_id=prepared.model_row.model_id, provider_type=prepared.provider_type
                )
            await self._record(
                prepared, status=RequestStatus.SUCCEEDED, usage=usage,
                response_text="".join(chunks),
            )
        except Exception as exc:
            if prepared is not None:
                if self._health is not None and isinstance(exc, ProviderError):
                    await self._health.record_failure(
                        model_id=prepared.model_row.model_id,
                        provider_type=prepared.provider_type,
                        error_code=exc.code.value,
                    )
                await self._record(prepared, status=RequestStatus.FAILED, usage=usage, error=exc)
            yield StreamEvent(
                type=StreamEventType.ERROR,
                error=_error_to_normalized(exc, prepared),
            )


def _error_to_normalized(exc: Exception, prepared: PreparedInvocation | None) -> NormalizedProviderError:
    provider = prepared.provider_type if prepared else ProviderType.OPENAI
    if isinstance(exc, AppError):
        return NormalizedProviderError(
            code=exc.code,
            message=exc.message,
            provider=provider,
            status_code=exc.status_code,
            recovery_action=exc.recovery_action,
        )
    return NormalizedProviderError(
        code=ErrorCode.PROVIDER_RESPONSE_INVALID,
        message="Unexpected error during AI streaming",
        provider=provider,
        status_code=502,
    )

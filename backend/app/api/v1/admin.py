from __future__ import annotations

from typing import Annotated

from fastapi import Request, APIRouter, Depends
from pydantic import BaseModel, SecretStr
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai_adapters.base import error_from_normalized
from app.ai_adapters.models import ConnectionConfig
from app.ai_orchestrator.models import AIModel
from app.ai_usage.models import AIUsageRecord, ProviderHealthEvent
from app.api.v1.dependencies import AuthContext, get_auth_context, get_container, get_session
from app.api.v1.envelope import success
from app.core.enums import Permission, ProviderType
from app.core.errors import AuthorizationError, NotFoundError
from app.db.audit import AuditService

router = APIRouter(prefix="/admin/ai", tags=["admin-ai"])


def _require_admin(auth: AuthContext) -> None:
    if Permission.AI_ADMIN not in auth.permissions:
        raise AuthorizationError("Administrator permissions required")


class AdminProviderPolicyUpdate(BaseModel):
    provider_type: ProviderType
    managed_available: bool | None = None
    enabled: bool | None = None


@router.get("/providers")
async def list_admin_providers(
    auth: Annotated[AuthContext, Depends(get_auth_context)],
    session: Annotated[AsyncSession, Depends(get_session)],
    request: Request,
    container=Depends(get_container),
):
    _require_admin(auth)
    settings = container.settings
    providers = []
    for provider_type in container.registry.supported_types():
        managed_key_attr = {
            ProviderType.OPENAI: "managed_openai_api_key",
            ProviderType.ANTHROPIC: "managed_anthropic_api_key",
            ProviderType.GEMINI: "managed_gemini_api_key",
        }.get(provider_type)
        models = (
            await session.execute(
                select(AIModel).where(AIModel.provider_type == provider_type)
            )
        ).scalars().all()
        providers.append({
            "provider_type": provider_type.value,
            "managed_credential_configured": bool(getattr(settings, managed_key_attr, ""))
            if managed_key_attr else False,
            "models": [
                {
                    "id": m.id,
                    "model_id": m.model_id,
                    "is_enabled": m.is_enabled,
                    "is_managed_available": m.is_managed_available,
                    "health_status": m.health_status,
                }
                for m in models
            ],
        })
    return success(providers, request)


@router.patch("/providers")
async def update_admin_providers(
    payload: AdminProviderPolicyUpdate,
    auth: Annotated[AuthContext, Depends(get_auth_context)],
    session: Annotated[AsyncSession, Depends(get_session)],
    request: Request,
):
    _require_admin(auth)
    stmt = select(AIModel).where(AIModel.provider_type == payload.provider_type)
    models = (await session.execute(stmt)).scalars().all()
    for model in models:
        if payload.managed_available is not None:
            model.is_managed_available = payload.managed_available
        if payload.enabled is not None:
            model.is_enabled = payload.enabled
    await AuditService(session).record(
        action="admin.ai.providers.updated",
        resource_type="ai_provider_policy",
        organization_id=auth.organization_id,
        actor_user_id=auth.user_id,
        metadata={
            "provider_type": payload.provider_type.value,
            "managed_available": payload.managed_available,
            "enabled": payload.enabled,
        },
        correlation_id=auth.correlation_id,
    )
    await session.flush()
    return success({"updated_models": len(models)}, request)


@router.post("/models/{model_id}/disable")
async def disable_model(
    model_id: str,
    auth: Annotated[AuthContext, Depends(get_auth_context)],
    session: Annotated[AsyncSession, Depends(get_session)],
    request: Request,
    container=Depends(get_container),
):
    _require_admin(auth)
    model = (
        await session.execute(
            select(AIModel).where((AIModel.id == model_id) | (AIModel.model_id == model_id))
        )
    ).scalars().first()
    if model is None:
        raise NotFoundError("AI model not found")
    model.is_enabled = False
    model.health_status = "DISABLED"
    await container.health.manual_disable(
        model_id=model.model_id,
        provider_type=model.provider_type,
        reason="Emergency disablement by admin",
    )
    await AuditService(session).record(
        action="admin.ai.model.disabled",
        resource_type="ai_model",
        resource_id=model.id,
        organization_id=auth.organization_id,
        actor_user_id=auth.user_id,
        metadata={"model_id": model.model_id},
        correlation_id=auth.correlation_id,
    )
    await session.flush()
    return success({"model_id": model.model_id, "is_enabled": False}, request)


@router.get("/usage")
async def admin_usage(
    auth: Annotated[AuthContext, Depends(get_auth_context)],
    session: Annotated[AsyncSession, Depends(get_session)],
    request: Request,
):
    _require_admin(auth)
    rows = (
        await session.execute(
            select(
                AIUsageRecord.provider_type,
                AIUsageRecord.model_id,
                AIUsageRecord.ai_mode,
                func.count(AIUsageRecord.id).label("requests"),
                func.sum(AIUsageRecord.total_tokens).label("total_tokens"),
                func.sum(AIUsageRecord.estimated_cost_usd).label("estimated_cost_usd"),
            )
            .group_by(
                AIUsageRecord.provider_type, AIUsageRecord.model_id, AIUsageRecord.ai_mode
            )
            .order_by(func.sum(AIUsageRecord.estimated_cost_usd).desc())
            .limit(200)
        )
    ).all()
    return success(
        [
            {
                "provider_type": r.provider_type.value,
                "model_id": r.model_id,
                "ai_mode": r.ai_mode.value,
                "requests": int(r.requests or 0),
                "total_tokens": int(r.total_tokens or 0),
                "estimated_cost_usd": str(r.estimated_cost_usd or 0),
            }
            for r in rows
        ],
        request,
    )


@router.get("/usage/summary")
async def admin_usage_summary(
    auth: Annotated[AuthContext, Depends(get_auth_context)],
    session: Annotated[AsyncSession, Depends(get_session)],
    request: Request,
):
    _require_admin(auth)
    row = (
        await session.execute(
            select(
                func.count(AIUsageRecord.id).label("requests"),
                func.sum(AIUsageRecord.total_tokens).label("total_tokens"),
                func.sum(AIUsageRecord.estimated_cost_usd).label("estimated_cost_usd"),
            )
        )
    ).one()
    by_task = (
        await session.execute(
            select(
                AIUsageRecord.task_type,
                func.count(AIUsageRecord.id).label("requests"),
                func.sum(AIUsageRecord.estimated_cost_usd).label("estimated_cost_usd"),
            )
            .group_by(AIUsageRecord.task_type)
        )
    ).all()
    return success(
        {
            "total_requests": int(row.requests or 0),
            "total_tokens": int(row.total_tokens or 0),
            "total_estimated_cost_usd": str(row.estimated_cost_usd or 0),
            "by_task": [
                {
                    "task_type": r.task_type.value,
                    "requests": int(r.requests or 0),
                    "estimated_cost_usd": str(r.estimated_cost_usd or 0),
                }
                for r in by_task
            ],
        },
        request,
    )


@router.get("/quotas")
async def admin_quotas(
    auth: Annotated[AuthContext, Depends(get_auth_context)],
    session: Annotated[AsyncSession, Depends(get_session)],
    request: Request,
):
    _require_admin(auth)
    from app.ai_usage.models import ManagedAIPlan, ManagedAIQuota

    rows = (
        await session.execute(
            select(ManagedAIQuota, ManagedAIPlan.name)
            .join(ManagedAIPlan, ManagedAIQuota.plan_id == ManagedAIPlan.id)
            .order_by(ManagedAIQuota.created_at.desc())
            .limit(200)
        )
    ).all()
    return success(
        [
            {
                "quota_id": q.id,
                "organization_id": q.organization_id,
                "plan_name": plan_name,
                "period_start": q.period_start.isoformat(),
                "period_end": q.period_end.isoformat(),
                "credit_limit_usd": str(q.credit_limit_usd),
                "credits_used_usd": str(q.credits_used_usd),
                "credits_remaining_usd": str(q.credit_limit_usd - q.credits_used_usd),
                "token_limit": q.token_limit,
                "tokens_used": q.tokens_used,
                "is_active": q.is_active,
            }
            for q, plan_name in rows
        ],
        request,
    )


@router.get("/health")
async def admin_health(
    auth: Annotated[AuthContext, Depends(get_auth_context)],
    session: Annotated[AsyncSession, Depends(get_session)],
    request: Request,
    container=Depends(get_container),
):
    _require_admin(auth)
    models = (await session.execute(select(AIModel))).scalars().all()
    snapshots = [await container.health.snapshot(m.model_id) for m in models]
    events = (
        await session.execute(
            select(ProviderHealthEvent).order_by(ProviderHealthEvent.occurred_at.desc()).limit(50)
        )
    ).scalars().all()
    return success(
        {
            "cache_backend": container.cache.backend_name,
            "rate_limit_requests_per_minute": container.settings.ai_rate_limit_requests_per_minute,
            "health_failure_threshold": container.settings.ai_health_failure_threshold,
            "health_cooldown_seconds": container.settings.ai_health_cooldown_seconds,
            "models": snapshots,
            "recent_events": [
                {
                    "provider_type": e.provider_type.value,
                    "model_id": e.model_id,
                    "previous_status": e.previous_status,
                    "new_status": e.new_status,
                    "previous_circuit_state": e.previous_circuit_state,
                    "new_circuit_state": e.new_circuit_state,
                    "error_code": e.error_code,
                    "reason": e.reason,
                    "occurred_at": e.occurred_at.isoformat(),
                }
                for e in events
            ],
        },
        request,
    )


@router.post("/models/{model_id}/health-check")
async def admin_model_health_check(
    model_id: str,
    auth: Annotated[AuthContext, Depends(get_auth_context)],
    session: Annotated[AsyncSession, Depends(get_session)],
    request: Request,
    container=Depends(get_container),
):
    _require_admin(auth)
    model = (
        await session.execute(
            select(AIModel).where((AIModel.id == model_id) | (AIModel.model_id == model_id))
        )
    ).scalars().first()
    if model is None:
        raise NotFoundError("AI model not found")
    settings = container.settings
    managed_key_attr = {
        ProviderType.OPENAI: "managed_openai_api_key",
        ProviderType.ANTHROPIC: "managed_anthropic_api_key",
        ProviderType.GEMINI: "managed_gemini_api_key",
    }.get(model.provider_type)
    key = getattr(settings, managed_key_attr, "") if managed_key_attr else ""
    config = ConnectionConfig(
        provider_type=model.provider_type,
        api_key=SecretStr(key or "health-check-probe"),
        endpoint_url=None,
        organization_id="",
        connection_id="",
    )
    adapter = container.registry.get_adapter(model.provider_type)
    try:
        validation = await adapter.validate_connection(config)
        if validation.status.value == "ACTIVE":
            await container.health.record_success(
                model_id=model.model_id, provider_type=model.provider_type
            )
        else:
            await container.health.record_failure(
                model_id=model.model_id,
                provider_type=model.provider_type,
                error_code=validation.error_code.value if validation.error_code else "PROVIDER_UNAVAILABLE",
            )
    except Exception as exc:
        normalized = adapter.normalize_error(exc)
        await container.health.record_failure(
            model_id=model.model_id,
            provider_type=model.provider_type,
            error_code=normalized.code.value,
        )
        raise error_from_normalized(normalized) from exc
    snapshot = await container.health.snapshot(model.model_id)
    await AuditService(session).record(
        action="admin.ai.model.health_check",
        resource_type="ai_model",
        resource_id=model.id,
        organization_id=auth.organization_id,
        actor_user_id=auth.user_id,
        metadata={"health_status": snapshot["health_status"], "circuit_state": snapshot["circuit_state"]},
        correlation_id=auth.correlation_id,
    )
    return success(snapshot, request)


@router.post("/models/{model_id}/enable")
async def admin_enable_model(
    model_id: str,
    auth: Annotated[AuthContext, Depends(get_auth_context)],
    session: Annotated[AsyncSession, Depends(get_session)],
    request: Request,
    container=Depends(get_container),
):
    _require_admin(auth)
    model = (
        await session.execute(
            select(AIModel).where((AIModel.id == model_id) | (AIModel.model_id == model_id))
        )
    ).scalars().first()
    if model is None:
        raise NotFoundError("AI model not found")
    await container.health.manual_enable(
        model_id=model.model_id, provider_type=model.provider_type
    )
    return success(
        {"model_id": model.model_id, "is_enabled": True, "health_status": "HEALTHY"}, request
    )

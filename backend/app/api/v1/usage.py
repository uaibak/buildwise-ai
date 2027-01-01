from __future__ import annotations

from datetime import date
from typing import Annotated

from fastapi import Request, APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai_orchestrator.schemas import AIUsagePublic, ManagedQuotaPublic
from app.ai_usage.models import AIUsageRecord, ManagedAIQuota, ManagedAIPlan
from app.api.v1.dependencies import AuthContext, get_auth_context, get_session
from app.api.v1.envelope import success
from app.core.errors import NotFoundError

router = APIRouter(prefix="/ai", tags=["ai-usage"])


@router.get("/usage")
async def get_usage(
    auth: Annotated[AuthContext, Depends(get_auth_context)],
    session: Annotated[AsyncSession, Depends(get_session)],
    request: Request,
    limit: int = 100,
):
    rows = (
        await session.execute(
            select(AIUsageRecord)
            .where(
                AIUsageRecord.organization_id == auth.organization_id,
                AIUsageRecord.user_id == auth.user_id,
            )
            .order_by(AIUsageRecord.recorded_at.desc())
            .limit(min(max(limit, 1), 500))
        )
    ).scalars().all()
    return success([AIUsagePublic.model_validate(r).model_dump(mode="json") for r in rows], request)


@router.get("/managed/quota")
async def get_managed_quota(
    auth: Annotated[AuthContext, Depends(get_auth_context)],
    session: Annotated[AsyncSession, Depends(get_session)],
    request: Request,
):
    today = date.today()
    quota = (
        await session.execute(
            select(ManagedAIQuota).where(
                ManagedAIQuota.organization_id == auth.organization_id,
                ManagedAIQuota.is_active.is_(True),
                ManagedAIQuota.period_start <= today,
                ManagedAIQuota.period_end >= today,
            )
        )
    ).scalars().first()
    if quota is None:
        raise NotFoundError("No active Managed AI quota for this organization")
    plan = await session.get(ManagedAIPlan, quota.plan_id)
    if plan is None:
        raise NotFoundError("Managed AI plan not found")
    return success(
        ManagedQuotaPublic(
            plan_name=plan.name,
            period_start=quota.period_start,
            period_end=quota.period_end,
            credit_limit_usd=quota.credit_limit_usd,
            credits_used_usd=quota.credits_used_usd,
            credits_remaining_usd=quota.credit_limit_usd - quota.credits_used_usd,
            token_limit=quota.token_limit,
            tokens_used=quota.tokens_used,
            tokens_remaining=max(0, quota.token_limit - quota.tokens_used),
        ).model_dump(mode="json"),
        request,
    )

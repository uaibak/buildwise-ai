from __future__ import annotations

import json
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai_orchestrator.schemas import AIRequestCreate
from app.ai_orchestrator.service import AIOrchestrator
from app.api.v1.dependencies import (
    AuthContext,
    get_container,
    get_session,
    require_permission,
)
from app.api.v1.envelope import success
from app.core.enums import ErrorCode, Permission, RecoveryAction
from app.core.errors import RateLimitExceededError
from app.db.audit import AuditService

router = APIRouter(prefix="/ai/requests", tags=["ai-requests"])


def _build_orchestrator(container, session: AsyncSession) -> AIOrchestrator:
    return AIOrchestrator(
        settings=container.settings,
        session=session,
        encryption=container.encryption,
        registry=container.registry,
        tools=container.tools,
        audit=AuditService(session),
        health=container.health,
    )


async def _enforce_rate_limit(container, auth: AuthContext) -> None:
    decision = await container.rate_limiter.check(
        organization_id=auth.organization_id, user_id=auth.user_id
    )
    if not decision.allowed:
        raise RateLimitExceededError("AI request rate limit exceeded")


def _rate_limit_headers(container, auth: AuthContext) -> dict[str, str]:
    return {"X-RateLimit-Limit": str(container.settings.ai_rate_limit_requests_per_minute)}


@router.post("")
async def create_request(
    payload: AIRequestCreate,
    auth: Annotated[AuthContext, Depends(require_permission(Permission.AI_USE))],
    session: Annotated[AsyncSession, Depends(get_session)],
    request: Request,
    container=Depends(get_container),
):
    try:
        await _enforce_rate_limit(container, auth)
    except RateLimitExceededError as exc:
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "data": None,
                "meta": {"request_id": auth.request_id},
                "error": {
                    "code": ErrorCode.RATE_LIMIT_EXCEEDED.value,
                    "message": exc.message,
                    "recovery_action": RecoveryAction.RETRY_LATER.value,
                    "details": exc.details,
                },
            },
            headers={"Retry-After": str(exc.details.get("retry_after_seconds", 60))},
        )
    orchestrator = _build_orchestrator(container, session)
    result = await orchestrator.execute(
        payload,
        user_id=auth.user_id,
        organization_id=auth.organization_id,
        permissions=auth.permissions,
        correlation_id=auth.correlation_id,
    )
    response = success(result.model_dump(), request)
    response.headers.update(_rate_limit_headers(container, auth))
    return response


@router.post("/stream")
async def stream_request(
    payload: AIRequestCreate,
    auth: Annotated[AuthContext, Depends(require_permission(Permission.AI_USE))],
    session: Annotated[AsyncSession, Depends(get_session)],
    container=Depends(get_container),
):
    try:
        await _enforce_rate_limit(container, auth)
    except RateLimitExceededError as exc:
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "data": None,
                "meta": {"request_id": auth.request_id},
                "error": {
                    "code": ErrorCode.RATE_LIMIT_EXCEEDED.value,
                    "message": exc.message,
                    "recovery_action": RecoveryAction.RETRY_LATER.value,
                    "details": exc.details,
                },
            },
            headers={"Retry-After": str(exc.details.get("retry_after_seconds", 60))},
        )
    orchestrator = _build_orchestrator(container, session)

    async def event_generator():
        async for event in orchestrator.stream(
            payload,
            user_id=auth.user_id,
            organization_id=auth.organization_id,
            permissions=auth.permissions,
            correlation_id=auth.correlation_id,
        ):
            yield f"data: {json.dumps(event.model_dump(mode='json'), default=str)}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "X-Request-Id": auth.request_id,
            **_rate_limit_headers(container, auth),
        },
    )

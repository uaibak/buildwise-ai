from __future__ import annotations

from typing import Annotated

from fastapi import Request, APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai_orchestrator.preferences import PreferenceService
from app.ai_orchestrator.schemas import AIPreferencesUpdate
from app.api.v1.dependencies import AuthContext, get_auth_context, get_session
from app.api.v1.envelope import success
from app.core.enums import Permission
from app.core.errors import AuthorizationError
from app.db.audit import AuditService

router = APIRouter(prefix="/ai/preferences", tags=["ai-preferences"])


@router.get("")
async def get_preferences(
    auth: Annotated[AuthContext, Depends(get_auth_context)],
    session: Annotated[AsyncSession, Depends(get_session)],
    request: Request,
):
    prefs = await PreferenceService(session).get_effective(
        organization_id=auth.organization_id, user_id=auth.user_id
    )
    return success(prefs.model_dump(), request)


@router.patch("")
async def update_preferences(
    payload: AIPreferencesUpdate,
    auth: Annotated[AuthContext, Depends(get_auth_context)],
    session: Annotated[AsyncSession, Depends(get_session)],
    request: Request,
):
    if payload.scope != "USER" and Permission.AI_CONFIGURE_ORG not in auth.permissions:
        raise AuthorizationError("Only admins may update organization-wide AI preferences")
    prefs = await PreferenceService(session).update(
        organization_id=auth.organization_id, user_id=auth.user_id, payload=payload
    )
    await AuditService(session).record(
        action="ai.preferences.updated",
        resource_type="ai_preferences",
        organization_id=auth.organization_id,
        actor_user_id=auth.user_id,
        metadata={"scope": payload.scope.value, "mode": prefs.mode.value},
        correlation_id=auth.correlation_id,
    )
    await session.flush()
    return success(prefs.model_dump(), request)

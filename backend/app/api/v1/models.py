from __future__ import annotations

from typing import Annotated

from fastapi import Request, APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai_orchestrator.capabilities import get_capability_map
from app.ai_orchestrator.models import AIModel
from app.ai_orchestrator.schemas import AIModelPublic, ModelCapabilityPublic
from app.api.v1.dependencies import AuthContext, get_auth_context, get_session
from app.api.v1.envelope import success
from app.core.errors import NotFoundError

router = APIRouter(prefix="/ai/models", tags=["ai-models"])


@router.get("")
async def list_models(
    auth: Annotated[AuthContext, Depends(get_auth_context)],
    session: Annotated[AsyncSession, Depends(get_session)],
    request: Request,
):
    rows = (
        await session.execute(
            select(AIModel).where(AIModel.is_enabled.is_(True)).order_by(AIModel.display_name)
        )
    ).scalars().all()
    return success([AIModelPublic.model_validate(r).model_dump() for r in rows], request)


@router.get("/{model_id}/capabilities")
async def get_model_capabilities(
    model_id: str,
    auth: Annotated[AuthContext, Depends(get_auth_context)],
    session: Annotated[AsyncSession, Depends(get_session)],
    request: Request,
):
    row = (
        await session.execute(
            select(AIModel).where(
                (AIModel.id == model_id) | (AIModel.model_id == model_id)
            )
        )
    ).scalars().first()
    if row is None:
        raise NotFoundError("AI model not found")
    caps = await get_capability_map(session, row.id)
    return success(
        ModelCapabilityPublic(
            model_id=row.model_id,
            capabilities={k.value: v for k, v in caps.items()},
            max_context_tokens=row.max_context_tokens,
        ).model_dump(),
        request,
    )

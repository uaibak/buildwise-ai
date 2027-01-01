from __future__ import annotations

from typing import Annotated

from fastapi import Request, APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai_orchestrator.models import AIConversation, AIMessage
from app.api.v1.dependencies import AuthContext, get_auth_context, get_session
from app.api.v1.envelope import success
from app.core.errors import NotFoundError

router = APIRouter(prefix="/ai/conversations", tags=["ai-conversations"])


@router.get("")
async def list_conversations(
    auth: Annotated[AuthContext, Depends(get_auth_context)],
    session: Annotated[AsyncSession, Depends(get_session)],
    request: Request,
):
    rows = (
        await session.execute(
            select(AIConversation).where(
                AIConversation.organization_id == auth.organization_id,
                AIConversation.user_id == auth.user_id,
            ).order_by(AIConversation.created_at.desc()).limit(100)
        )
    ).scalars().all()
    return success(
        [
            {
                "id": r.id,
                "title": r.title,
                "mode": r.mode.value,
                "project_id": r.project_id,
                "created_at": r.created_at.isoformat(),
            }
            for r in rows
        ],
        request,
    )


@router.get("/{conversation_id}/messages")
async def list_messages(
    conversation_id: str,
    auth: Annotated[AuthContext, Depends(get_auth_context)],
    session: Annotated[AsyncSession, Depends(get_session)],
    request: Request,
):
    conversation = await session.get(AIConversation, conversation_id)
    if (
        conversation is None
        or conversation.organization_id != auth.organization_id
        or conversation.user_id != auth.user_id
    ):
        raise NotFoundError("Conversation not found")
    rows = (
        await session.execute(
            select(AIMessage)
            .where(
                AIMessage.conversation_id == conversation_id,
                AIMessage.organization_id == auth.organization_id,
            )
            .order_by(AIMessage.created_at.asc())
        )
    ).scalars().all()
    return success(
        [
            {
                "id": m.id,
                "role": m.role,
                "content": m.content,
                "third_party_disclosed": m.third_party_disclosed,
                "created_at": m.created_at.isoformat(),
            }
            for m in rows
        ],
        request,
    )

from __future__ import annotations

from typing import Annotated

from fastapi import Request, APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.dependencies import get_container, get_session
from app.api.v1.envelope import success
from app.core.errors import AuthenticationError, TenantAccessError
from app.core.security import create_access_token, verify_password
from app.organizations.models import OrganizationMember
from app.users.models import User

router = APIRouter(prefix="/auth", tags=["auth"])


class TokenRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1)
    organization_id: str | None = None


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    organization_id: str


@router.post("/token")
async def issue_token(
    payload: TokenRequest,
    request: Request,
    container=Depends(get_container),
    session: Annotated[AsyncSession, Depends(get_session)] = None,  # type: ignore[assignment]
):
    user = (
        await session.execute(select(User).where(User.email == payload.email.lower()))
    ).scalars().first()
    if user is None or not user.is_active or not verify_password(payload.password, user.password_hash):
        raise AuthenticationError("Invalid email or password")

    stmt = select(OrganizationMember).where(
        OrganizationMember.user_id == user.id, OrganizationMember.is_active.is_(True)
    )
    if payload.organization_id:
        stmt = stmt.where(OrganizationMember.organization_id == payload.organization_id)
    member = (await session.execute(stmt)).scalars().first()
    if member is None:
        raise TenantAccessError("User has no active organization membership")

    token = create_access_token(
        subject=user.id,
        settings=container.settings,
        extra_claims={"org_id": member.organization_id, "role": member.role.value},
    )
    return success(
        TokenResponse(
            access_token=token,
            expires_in=container.settings.jwt_expire_minutes * 60,
            organization_id=member.organization_id,
        ).model_dump(),
        request,
    )

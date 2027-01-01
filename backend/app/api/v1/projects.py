from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.dependencies import AuthContext, get_auth_context, get_session
from app.api.v1.envelope import success
from app.core.enums import Permission
from app.db.audit import AuditService
from app.projects.models import Project

router = APIRouter(prefix="/projects", tags=["projects"])


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=2000)
    region: str = Field(default="Lahore", max_length=100)
    country_code: str = Field(default="PK", min_length=2, max_length=2)
    currency: str = Field(default="PKR", min_length=3, max_length=3)


@router.get("")
async def list_projects(
    auth: Annotated[AuthContext, Depends(get_auth_context)],
    session: Annotated[AsyncSession, Depends(get_session)],
    request: Request,
):
    rows = (
        await session.execute(
            select(Project)
            .where(Project.organization_id == auth.organization_id)
            .order_by(Project.created_at.desc())
            .limit(100)
        )
    ).scalars().all()
    return success(
        [
            {
                "id": p.id,
                "name": p.name,
                "description": p.description,
                "status": p.status,
                "region": p.region,
                "country_code": p.country_code,
                "currency": p.currency,
            }
            for p in rows
        ],
        request,
    )


@router.post("", status_code=201)
async def create_project(
    payload: ProjectCreate,
    auth: Annotated[AuthContext, Depends(get_auth_context)],
    session: Annotated[AsyncSession, Depends(get_session)],
    request: Request,
):
    if Permission.PROJECT_WRITE not in auth.permissions:
        from app.core.errors import AuthorizationError
        raise AuthorizationError("You do not have permission to create projects")
    project = Project(
        organization_id=auth.organization_id,
        created_by=auth.user_id,
        name=payload.name.strip(),
        description=payload.description,
        region=payload.region,
        country_code=payload.country_code.upper(),
        currency=payload.currency.upper(),
    )
    session.add(project)
    await session.flush()
    await AuditService(session).record(
        action="project.created",
        resource_type="project",
        resource_id=project.id,
        organization_id=auth.organization_id,
        actor_user_id=auth.user_id,
        metadata={"name": project.name, "region": project.region},
        correlation_id=auth.correlation_id,
    )
    return success(
        {
            "id": project.id,
            "name": project.name,
            "description": project.description,
            "status": project.status,
            "region": project.region,
            "country_code": project.country_code,
            "currency": project.currency,
        },
        request,
        status_code=201,
    )

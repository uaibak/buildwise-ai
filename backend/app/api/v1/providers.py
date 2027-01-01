from __future__ import annotations

from datetime import datetime, timezone
from typing import Annotated

from fastapi import Request, APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.audit import AuditService
from app.api.v1.dependencies import AuthContext, get_auth_context, get_container, get_session
from app.api.v1.envelope import success
from app.ai_orchestrator.credentials import CredentialResolver
from app.ai_orchestrator.models import AIProviderConnection
from app.ai_orchestrator.schemas import (
    AIProviderCreate,
    AIProviderPublic,
    AIProviderRotateKey,
    AIProviderUpdate,
)
from app.core.config import Settings
from app.core.encryption import mask_secret
from app.core.enums import ConnectionStatus, Permission, ProviderType
from app.core.errors import NotFoundError, ValidationAppError
from app.core.logging import get_logger
from app.core.security import new_id
from app.core.ssrf import SSRFValidator

logger = get_logger(__name__)
router = APIRouter(prefix="/ai/providers", tags=["ai-providers"])

_CUSTOM_ENDPOINT_ALLOWED = frozenset({
    ProviderType.OPENAI,
    ProviderType.OLLAMA,
    ProviderType.LM_STUDIO,
    ProviderType.CUSTOM_OPENAI,
})


def _public(row: AIProviderConnection) -> dict:
    return AIProviderPublic.model_validate(row).model_dump()


def _validate_endpoint(
    *, provider_type: ProviderType, endpoint_url: str | None, settings: Settings
) -> bool:
    if endpoint_url:
        if provider_type not in _CUSTOM_ENDPOINT_ALLOWED:
            raise ValidationAppError("Custom endpoints are only supported for OpenAI-compatible providers")
        SSRFValidator(settings).validate(endpoint_url)
        return True
    if provider_type == ProviderType.CUSTOM_OPENAI:
        raise ValidationAppError("A custom endpoint URL is required for custom_openai providers")
    return False


async def _get_connection(
    session: AsyncSession, *, auth: AuthContext, connection_id: str
) -> AIProviderConnection:
    row = (
        await session.execute(
            select(AIProviderConnection).where(
                AIProviderConnection.id == connection_id,
                AIProviderConnection.organization_id == auth.organization_id,
                AIProviderConnection.user_id == auth.user_id,
                AIProviderConnection.is_managed.is_(False),
            )
        )
    ).scalars().first()
    if row is None:
        raise NotFoundError("Provider connection not found")
    return row


@router.get("")
async def list_providers(
    auth: Annotated[AuthContext, Depends(get_auth_context)],
    session: Annotated[AsyncSession, Depends(get_session)],
    request: Request,
):
    rows = (
        await session.execute(
            select(AIProviderConnection).where(
                AIProviderConnection.organization_id == auth.organization_id,
                AIProviderConnection.user_id == auth.user_id,
                AIProviderConnection.is_managed.is_(False),
            ).order_by(AIProviderConnection.created_at.desc())
        )
    ).scalars().all()
    return success([_public(row) for row in rows], request)


@router.post("", status_code=201)
async def create_provider(
    payload: AIProviderCreate,
    auth: Annotated[AuthContext, Depends(get_auth_context)],
    session: Annotated[AsyncSession, Depends(get_session)],
    request: Request,
    container=Depends(get_container),
):
    if Permission.AI_CONFIGURE_OWN not in auth.permissions:
        from app.core.errors import AuthorizationError
        raise AuthorizationError("Not permitted to configure provider connections")
    settings: Settings = container.settings
    is_custom = _validate_endpoint(
        provider_type=payload.provider_type, endpoint_url=payload.endpoint_url, settings=settings
    )
    plain_key = payload.api_key.get_secret_value()
    row = AIProviderConnection(
        organization_id=auth.organization_id,
        user_id=auth.user_id,
        provider_type=payload.provider_type,
        display_name=payload.display_name,
        endpoint_url=payload.endpoint_url,
        is_custom_endpoint=is_custom,
        masked_credential_hint=mask_secret(plain_key),
        encrypted_secret="",
        encryption_key_id=container.encryption.active_key_id,
        secret_ref=new_id(),
        status=ConnectionStatus.UNTESTED,
        is_managed=False,
    )
    session.add(row)
    await session.flush()
    row.encrypted_secret = container.encryption.encrypt_secret(
        plain_key, organization_id=auth.organization_id, connection_id=row.id
    )
    await AuditService(session).record(
        action="ai.provider.created",
        resource_type="ai_provider_connection",
        resource_id=row.id,
        organization_id=auth.organization_id,
        actor_user_id=auth.user_id,
        metadata={"provider": row.provider_type.value, "custom_endpoint": is_custom},
        correlation_id=auth.correlation_id,
    )
    await session.flush()
    return success(_public(row), request, status_code=201)


@router.patch("/{connection_id}")
async def update_provider(
    connection_id: str,
    payload: AIProviderUpdate,
    auth: Annotated[AuthContext, Depends(get_auth_context)],
    session: Annotated[AsyncSession, Depends(get_session)],
    request: Request,
    container=Depends(get_container),
):
    row = await _get_connection(session, auth=auth, connection_id=connection_id)
    settings: Settings = container.settings
    if payload.endpoint_url is not None:
        is_custom = _validate_endpoint(
            provider_type=row.provider_type, endpoint_url=payload.endpoint_url, settings=settings
        )
        row.endpoint_url = payload.endpoint_url
        row.is_custom_endpoint = is_custom
        row.status = ConnectionStatus.UNTESTED
    if payload.display_name is not None:
        row.display_name = payload.display_name
    if payload.api_key is not None:
        plain = payload.api_key.get_secret_value()
        row.encrypted_secret = container.encryption.encrypt_secret(
            plain, organization_id=auth.organization_id, connection_id=row.id
        )
        row.masked_credential_hint = mask_secret(plain)
        row.encryption_key_id = container.encryption.active_key_id
        row.status = ConnectionStatus.UNTESTED
    await session.flush()
    return success(_public(row), request)


@router.delete("/{connection_id}")
async def delete_provider(
    connection_id: str,
    auth: Annotated[AuthContext, Depends(get_auth_context)],
    session: Annotated[AsyncSession, Depends(get_session)],
    request: Request,
):
    row = await _get_connection(session, auth=auth, connection_id=connection_id)
    row.is_revoked = True
    row.status = ConnectionStatus.REVOKED
    row.encrypted_secret = ""
    row.masked_credential_hint = "•" * 12
    await AuditService(session).record(
        action="ai.provider.revoked",
        resource_type="ai_provider_connection",
        resource_id=row.id,
        organization_id=auth.organization_id,
        actor_user_id=auth.user_id,
        correlation_id=auth.correlation_id,
    )
    await session.flush()
    return success({"id": row.id, "revoked": True}, request)


@router.post("/{connection_id}/test")
async def test_provider(
    connection_id: str,
    auth: Annotated[AuthContext, Depends(get_auth_context)],
    session: Annotated[AsyncSession, Depends(get_session)],
    request: Request,
    container=Depends(get_container),
):
    row = await _get_connection(session, auth=auth, connection_id=connection_id)
    resolver = CredentialResolver(container.settings, container.encryption)
    config = await resolver.resolve_byoai(
        session,
        organization_id=auth.organization_id,
        user_id=auth.user_id,
        provider_type=row.provider_type,
        connection_id=row.id,
    )
    adapter = container.registry.get_adapter(row.provider_type)
    result = await adapter.validate_connection(config)
    row.status = result.status
    row.last_tested_at = datetime.now(timezone.utc)
    row.last_error_code = result.error_code.value if result.error_code else None
    await session.flush()
    return success({**_public(row), "discovered_models": result.discovered_models,
                    "message": result.message}, request)


@router.post("/{connection_id}/rotate-key")
async def rotate_provider_key(
    connection_id: str,
    payload: AIProviderRotateKey,
    auth: Annotated[AuthContext, Depends(get_auth_context)],
    session: Annotated[AsyncSession, Depends(get_session)],
    request: Request,
    container=Depends(get_container),
):
    row = await _get_connection(session, auth=auth, connection_id=connection_id)
    plain = payload.api_key.get_secret_value()
    row.encrypted_secret = container.encryption.encrypt_secret(
        plain, organization_id=auth.organization_id, connection_id=row.id
    )
    row.masked_credential_hint = mask_secret(plain)
    row.encryption_key_id = container.encryption.active_key_id
    row.status = ConnectionStatus.UNTESTED
    row.is_revoked = False
    row.last_error_code = None
    await AuditService(session).record(
        action="ai.provider.key_rotated",
        resource_type="ai_provider_connection",
        resource_id=row.id,
        organization_id=auth.organization_id,
        actor_user_id=auth.user_id,
        correlation_id=auth.correlation_id,
    )
    await session.flush()
    return success(_public(row), request)

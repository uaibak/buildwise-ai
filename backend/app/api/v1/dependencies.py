from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Header, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.ai_adapters.registry import ProviderRegistry
from app.ai_tools.confirmation import ConfirmationService
from app.ai_tools.registry import ToolRegistry
from app.ai_usage.health import ProviderHealthMonitor
from app.core.cache import InMemoryStore, KeyValueStore, build_cache
from app.core.config import Settings
from app.core.encryption import EncryptionService
from app.core.rate_limit import RateLimiter
from app.estimation.tools import build_tool_registry
from app.core.enums import Permission, Role, ROLE_PERMISSIONS
from app.core.errors import AuthenticationError, AuthorizationError, TenantAccessError
from app.core.logging import correlation_id_var, request_id_var
from app.core.security import decode_access_token
from app.db.session import build_engine, build_session_factory
from app.organizations.models import OrganizationMember
from app.users.models import User

bearer_scheme = HTTPBearer(auto_error=False)


@dataclass
class AppContainer:
    settings: Settings
    engine: AsyncEngine
    session_factory: async_sessionmaker[AsyncSession]
    encryption: EncryptionService
    registry: ProviderRegistry
    tools: ToolRegistry
    cache: KeyValueStore
    rate_limiter: RateLimiter
    health: ProviderHealthMonitor
    confirmations: ConfirmationService

    async def aclose(self) -> None:
        await self.registry.aclose()
        await self.cache.close()
        await self.engine.dispose()


def build_test_container(
    settings: Settings,
    engine: AsyncEngine,
    *,
    registry: ProviderRegistry | None = None,
) -> AppContainer:
    """Build a container over an existing engine (used by tests)."""
    cache = InMemoryStore()
    confirmations = ConfirmationService(
        ttl_seconds=settings.ai_confirmation_ttl_seconds,
        secret=settings.encryption_key or settings.jwt_secret,
        store=cache,
    )
    return AppContainer(
        settings=settings,
        engine=engine,
        session_factory=async_sessionmaker(engine, expire_on_commit=False),
        encryption=EncryptionService.from_settings(settings),
        registry=registry or ProviderRegistry(settings),
        tools=build_tool_registry(confirmations),
        cache=cache,
        rate_limiter=RateLimiter(cache, settings),
        health=ProviderHealthMonitor(settings, cache),
        confirmations=confirmations,
    )


async def build_container(settings: Settings) -> AppContainer:
    cache = await build_cache(settings)
    confirmations = ConfirmationService(
        ttl_seconds=settings.ai_confirmation_ttl_seconds,
        secret=settings.encryption_key or settings.jwt_secret,
        store=cache,
    )
    engine = build_engine(settings)
    return AppContainer(
        settings=settings,
        engine=engine,
        session_factory=build_session_factory(engine),
        encryption=EncryptionService.from_settings(settings),
        registry=ProviderRegistry(settings),
        tools=build_tool_registry(confirmations),
        cache=cache,
        rate_limiter=RateLimiter(cache, settings),
        health=ProviderHealthMonitor(settings, cache),
        confirmations=confirmations,
    )


@dataclass(frozen=True)
class AuthContext:
    user_id: str
    organization_id: str
    role: Role
    permissions: frozenset[Permission]
    request_id: str
    correlation_id: str


def get_container(request: Request) -> AppContainer:
    return request.app.state.container


async def get_session(
    container: Annotated[AppContainer, Depends(get_container)],
) -> AsyncSession:
    async with container.session_factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


async def get_auth_context(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
    x_organization_id: Annotated[str | None, Header()] = None,
    session: Annotated[AsyncSession, Depends(get_session)] = None,  # type: ignore[assignment]
) -> AuthContext:
    container = get_container(request)
    request_id = request.headers.get("x-request-id") or str(uuid.uuid4())
    correlation_id = request.headers.get("x-correlation-id") or uuid.uuid4().hex[:16]
    request.state.request_id = request_id
    request_id_var.set(request_id)
    correlation_id_var.set(correlation_id)

    if credentials is None or credentials.scheme.lower() != "bearer":
        raise AuthenticationError("Bearer authentication is required")
    payload = decode_access_token(credentials.credentials, container.settings)
    user_id = str(payload.get("sub") or "")
    org_id = x_organization_id or str(payload.get("org_id") or "")
    if not user_id or not org_id:
        raise AuthenticationError("Access token and organization context are required")

    user = await session.get(User, user_id)
    if user is None or not user.is_active:
        raise AuthenticationError("User account is inactive or not found")
    member = (
        await session.execute(
            select(OrganizationMember).where(
                OrganizationMember.organization_id == org_id,
                OrganizationMember.user_id == user_id,
                OrganizationMember.is_active.is_(True),
            )
        )
    ).scalars().first()
    if member is None:
        raise TenantAccessError("User is not an active member of the selected organization")
    return AuthContext(
        user_id=user_id,
        organization_id=org_id,
        role=member.role,
        permissions=ROLE_PERMISSIONS.get(member.role, frozenset()),
        request_id=request_id,
        correlation_id=correlation_id,
    )


def require_permission(permission: Permission):
    async def _checker(auth: Annotated[AuthContext, Depends(get_auth_context)]) -> AuthContext:
        if permission not in auth.permissions:
            raise AuthorizationError(f"Missing required permission: {permission.value}")
        return auth

    return _checker

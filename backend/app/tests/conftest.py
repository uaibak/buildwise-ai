from __future__ import annotations

import base64
import os
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.core.config import Settings
from app.core.encryption import EncryptionService, LocalKeyProvider
from app.core.enums import ROLE_PERMISSIONS, ModelCapability, Role
from app.core.security import create_access_token, hash_password
from app.db.base import Base, import_all_models

import_all_models()


@pytest.fixture
def test_settings() -> Settings:
    return Settings(
        BUILDWISE_ENV="testing",
        BUILDWISE_DEBUG=False,
        DATABASE_URL="sqlite+aiosqlite:///:memory:",
        BUILDWISE_ENCRYPTION_KEY=base64.urlsafe_b64encode(os.urandom(32)).decode(),
        BUILDWISE_ENCRYPTION_KEY_ID="test-key-1",
        BUILDWISE_JWT_SECRET="test-jwt-secret-not-for-production-0123456789",
        BUILDWISE_ALLOW_LOCAL_AI_ENDPOINTS=True,
        BUILDWISE_APPROVED_LOCAL_ENDPOINTS="localhost:11434,127.0.0.1:11434,localhost:1234",
        AI_MAX_RETRIES=0,
    )


@pytest_asyncio.fixture
async def db_session(test_settings: Settings):
    engine = create_async_engine(
        test_settings.database_url,
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False, autoflush=False)
    async with factory() as session:
        yield session
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()


@pytest.fixture
def encryption(test_settings: Settings) -> EncryptionService:
    return EncryptionService(
        LocalKeyProvider(
            master_key_b64=test_settings.encryption_key,
            key_id=test_settings.encryption_key_id,
        )
    )


@pytest_asyncio.fixture
async def seeded(db_session: AsyncSession, test_settings: Settings) -> dict[str, Any]:
    from app.ai_orchestrator.models import AIModel, ModelCapability as CapRow, PromptTemplate
    from app.ai_usage.models import ManagedAIPlan, ManagedAIQuota
    from app.organizations.models import Organization, OrganizationMember, RolePermission
    from app.projects.models import Project
    from app.users.models import User

    org = Organization(
        name="Test Construction Co", slug="test-construction", country_code="PK",
        default_currency="PKR", ai_allowed_modes_json='["BYOAI", "MANAGED"]',
        ai_allowed_providers_json='["openai", "anthropic", "gemini"]',
    )
    other_org = Organization(name="Other Org", slug="other-org")
    user = User(
        email="engineer@example.com", full_name="Test Engineer",
        password_hash=hash_password("TestPassword123!"),
    )
    admin = User(
        email="admin@example.com", full_name="Admin User",
        password_hash=hash_password("AdminPassword123!"), is_superuser=True,
    )
    outsider = User(
        email="outsider@example.com", full_name="Outsider",
        password_hash=hash_password("OutsiderPassword123!"),
    )
    db_session.add_all([org, other_org, user, admin, outsider])
    await db_session.flush()

    db_session.add_all([
        OrganizationMember(organization_id=org.id, user_id=user.id, role=Role.MEMBER),
        OrganizationMember(organization_id=org.id, user_id=admin.id, role=Role.OWNER),
        OrganizationMember(organization_id=other_org.id, user_id=outsider.id, role=Role.OWNER),
    ])
    for role, perms in ROLE_PERMISSIONS.items():
        for perm in perms:
            db_session.add(RolePermission(role=role, permission=perm))

    project = Project(
        organization_id=org.id, name="Lahore Residence", currency="PKR",
        country_code="PK", region="Lahore", created_by=user.id,
    )
    db_session.add(project)
    model = AIModel(
        provider_type="openai", model_id="gpt-4o-mini", display_name="GPT-4o mini",
        max_context_tokens=128000, is_enabled=True, is_managed_available=True,
        input_cost_per_1m_usd=0.15, output_cost_per_1m_usd=0.60,
    )
    db_session.add(model)
    await db_session.flush()
    for cap in ModelCapability:
        db_session.add(CapRow(model_id=model.id, capability=cap, supported=True))
    db_session.add(PromptTemplate(
        name="general_assistant", version=1, task_type="general_assistant",
        system_template="You are BuildWise. NEVER calculate financial figures.",
        user_template="Context: {context}\nUser: {message}", is_active=True,
    ))
    plan = ManagedAIPlan(
        name="Starter", monthly_credit_usd=Decimal("10.000000"),
        monthly_token_limit=1_000_000, allowed_models_json=["gpt-4o-mini"],
    )
    db_session.add(plan)
    await db_session.flush()
    today = date.today()
    quota = ManagedAIQuota(
        organization_id=org.id, plan_id=plan.id,
        period_start=today - timedelta(days=1), period_end=today + timedelta(days=30),
        credit_limit_usd=Decimal("10.000000"), credits_used_usd=Decimal("0"),
        token_limit=1_000_000, tokens_used=0,
    )
    db_session.add(quota)
    await db_session.flush()

    token = create_access_token(
        subject=user.id, settings=test_settings, extra_claims={"org_id": org.id, "role": "MEMBER"}
    )
    admin_token = create_access_token(
        subject=admin.id, settings=test_settings, extra_claims={"org_id": org.id, "role": "OWNER"}
    )
    return {
        "session": db_session,
        "settings": test_settings,
        "org": org,
        "other_org": other_org,
        "user": user,
        "admin": admin,
        "outsider": outsider,
        "project": project,
        "model": model,
        "plan": plan,
        "quota": quota,
        "token": token,
        "admin_token": admin_token,
    }


_STATE: dict[str, Any] = {"status_code": 200, "calls": [], "tool_calls": []}


class FakeAdapter:
    """In-memory provider adapter used to test orchestration without external APIs."""

    provider_type = "openai"

    def __init__(self, settings: Settings) -> None:
        from app.ai_adapters.base import BaseProviderAdapter
        from app.ai_adapters.models import (
            ConnectionConfig, ConnectionValidation, ModelCapabilitiesInfo,
            NormalizedProviderError, ProviderRequest, ProviderResponse, ProviderUsage,
            StreamEvent, StreamEventType,
        )
        from app.core.enums import ConnectionStatus, ErrorCode, ModelCapability, ProviderType, RecoveryAction
        from app.core.errors import ProviderAuthError

        class _Adapter(BaseProviderAdapter):
            provider_type = ProviderType.OPENAI

            async def validate_connection(self, config: ConnectionConfig) -> ConnectionValidation:
                _STATE["calls"].append(("validate", config.api_key.get_secret_value()))
                if _STATE["status_code"] == 401:
                    return ConnectionValidation(
                        status=ConnectionStatus.INVALID,
                        error_code=ErrorCode.INVALID_CREDENTIALS,
                        message="Invalid key",
                    )
                return ConnectionValidation(
                    status=ConnectionStatus.ACTIVE, discovered_models=["gpt-4o-mini"]
                )

            async def discover_capabilities(self, model_id: str) -> ModelCapabilitiesInfo:
                return ModelCapabilitiesInfo(
                    model_id=model_id, capabilities={c: True for c in ModelCapability}
                )

            async def generate(self, request: ProviderRequest) -> ProviderResponse:
                _STATE["calls"].append(("generate", request.connection.api_key.get_secret_value()))
                if _STATE["status_code"] == 401:
                    raise ProviderAuthError("Provider rejected credential")
                tool_calls = []
                for call in _STATE.get("tool_calls", []):
                    from app.ai_adapters.models import ProviderToolCall
                    tool_calls.append(ProviderToolCall.model_validate(call))
                return ProviderResponse(
                    text="Use approved Pakistani suppliers. Financial totals come from deterministic services.",
                    usage=ProviderUsage(prompt_tokens=20, completion_tokens=10, total_tokens=30),
                    model_id=request.model_id,
                    tool_calls=tool_calls,
                )

            async def stream(self, request: ProviderRequest):
                _STATE["calls"].append(("stream", request.connection.api_key.get_secret_value()))
                yield StreamEvent(type=StreamEventType.TEXT_DELTA, text_delta="Deterministic BOQ only. ")
                yield StreamEvent(type=StreamEventType.DONE, usage=ProviderUsage(total_tokens=15))

            def normalize_error(self, exception: Exception) -> NormalizedProviderError:
                return NormalizedProviderError(
                    code=ErrorCode.INVALID_CREDENTIALS, message="Auth failed",
                    provider=ProviderType.OPENAI, status_code=401,
                    recovery_action=RecoveryAction.CHECK_CREDENTIALS,
                )

            def extract_usage(self, response: Any) -> ProviderUsage:
                return ProviderUsage()

        self._inner = _Adapter(settings)

    def __getattr__(self, name: str):
        return getattr(self._inner, name)


@pytest_asyncio.fixture
async def api_client(seeded):
    _STATE["status_code"] = 200
    _STATE["calls"] = []
    _STATE["tool_calls"] = []
    await seeded["session"].commit()
    from app.ai_adapters.registry import ProviderRegistry
    from app.ai_tools.confirmation import ConfirmationService
    from app.ai_usage.health import ProviderHealthMonitor
    from app.api.v1.dependencies import AppContainer
    from app.core.cache import InMemoryStore
    from app.core.rate_limit import RateLimiter
    from app.estimation.tools import build_tool_registry
    from app.main import create_app
    import httpx

    settings: Settings = seeded["settings"]
    engine = seeded["session"].bind
    cache = InMemoryStore()
    confirmations = ConfirmationService(
        ttl_seconds=settings.ai_confirmation_ttl_seconds,
        secret=settings.encryption_key or settings.jwt_secret,
        store=cache,
    )
    container = AppContainer(
        settings=settings,
        engine=engine,
        session_factory=async_sessionmaker(engine, expire_on_commit=False),
        encryption=EncryptionService(
            LocalKeyProvider(master_key_b64=settings.encryption_key, key_id=settings.encryption_key_id)
        ),
        registry=ProviderRegistry(settings),
        tools=build_tool_registry(confirmations),
        cache=cache,
        rate_limiter=RateLimiter(cache, settings),
        health=ProviderHealthMonitor(settings, cache),
        confirmations=confirmations,
    )
    container.registry.register("openai", FakeAdapter)
    app = create_app(settings)
    app.state.container = container
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        yield client, container


def _headers(seeded, *, admin: bool = False) -> dict[str, str]:
    return {"Authorization": f"Bearer {seeded['admin_token' if admin else 'token']}"}

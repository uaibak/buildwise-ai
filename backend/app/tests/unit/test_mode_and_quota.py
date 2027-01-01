from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy import select

from app.ai_orchestrator.capabilities import select_model, validate_capabilities
from app.ai_orchestrator.mode_resolver import resolve_ai_mode
from app.ai_orchestrator.preferences import PreferenceService
from app.ai_orchestrator.schemas import AIPreferencesUpdate
from app.core.enums import AIMode, ErrorCode, ModelCapability, ProviderType, TaskType
from app.core.errors import (
    ModePolicyDeniedError,
    ModeSwitchConsentError,
    UnsupportedCapabilityError,
)
from app.core.errors import ManagedQuotaExhaustedError
from app.ai_orchestrator.credentials import validate_managed_entitlement


def test_mode_resolution_never_switches_silently():
    with pytest.raises(ModeSwitchConsentError):
        resolve_ai_mode(
            current_mode=AIMode.BYOAI,
            requested_mode=AIMode.MANAGED,
            allowed_modes=[AIMode.BYOAI, AIMode.MANAGED],
            explicit_mode_switch_consent=False,
        )
    with pytest.raises(ModeSwitchConsentError):
        resolve_ai_mode(
            current_mode=AIMode.MANAGED,
            requested_mode=AIMode.BYOAI,
            allowed_modes=[AIMode.BYOAI, AIMode.MANAGED],
            explicit_mode_switch_consent=False,
        )


def test_mode_resolution_with_explicit_consent():
    result = resolve_ai_mode(
        current_mode=AIMode.BYOAI,
        requested_mode=AIMode.MANAGED,
        allowed_modes=[AIMode.BYOAI, AIMode.MANAGED],
        explicit_mode_switch_consent=True,
    )
    assert result.mode == AIMode.MANAGED
    assert result.changed is True


def test_mode_resolution_enforces_org_policy():
    with pytest.raises(ModePolicyDeniedError):
        resolve_ai_mode(
            current_mode=AIMode.BYOAI,
            requested_mode=AIMode.MANAGED,
            allowed_modes=[AIMode.BYOAI],
            explicit_mode_switch_consent=True,
        )
    with pytest.raises(ModePolicyDeniedError):
        resolve_ai_mode(
            current_mode=AIMode.MANAGED,
            requested_mode=None,
            allowed_modes=[],
            explicit_mode_switch_consent=True,
        )


@pytest.mark.asyncio
async def test_preferences_require_explicit_consent(seeded):
    service = PreferenceService(seeded["session"])
    with pytest.raises(ModeSwitchConsentError):
        await service.update(
            organization_id=seeded["org"].id,
            user_id=seeded["user"].id,
            payload=AIPreferencesUpdate(mode=AIMode.MANAGED),
        )
    updated = await service.update(
        organization_id=seeded["org"].id,
        user_id=seeded["user"].id,
        payload=AIPreferencesUpdate(
            mode=AIMode.MANAGED, explicit_mode_switch_consent=True,
            third_party_disclosure_ack=False,
        ),
    )
    assert updated.mode == AIMode.MANAGED


@pytest.mark.asyncio
async def test_capability_validation_and_model_routing(seeded):
    session = seeded["session"]
    model = seeded["model"]
    caps = await validate_capabilities(
        session, model.id, [ModelCapability.TEXT_GENERATION, ModelCapability.STRUCTURED_JSON]
    )
    assert caps[ModelCapability.TEXT_GENERATION] is True

    row_id, provider_model_id = await select_model(
        session,
        task_type=TaskType.BOQ_DISCUSSION,
        mode=AIMode.MANAGED,
        preferred_model_id=None,
        allowed_providers=[ProviderType.OPENAI],
        for_streaming=True,
    )
    assert row_id == model.id
    assert provider_model_id == "gpt-4o-mini"

    from app.ai_orchestrator.models import ModelCapability as CapRow
    row = (
        await session.execute(
            select(CapRow).where(
                CapRow.model_id == model.id, CapRow.capability == ModelCapability.TOOL_CALLING
            )
        )
    ).scalars().first()
    row.supported = False
    await session.flush()
    with pytest.raises(UnsupportedCapabilityError):
        await validate_capabilities(session, model.id, [ModelCapability.TOOL_CALLING])


@pytest.mark.asyncio
async def test_managed_quota_enforcement(seeded):
    session = seeded["session"]
    quota = seeded["quota"]
    result = await validate_managed_entitlement(
        session, organization_id=seeded["org"].id, estimated_cost_usd=Decimal("0.5")
    )
    assert result["credits_remaining_usd"] == Decimal("10.000000")
    quota.credits_used_usd = Decimal("9.999999")
    await session.flush()
    with pytest.raises(ManagedQuotaExhaustedError) as exc:
        await validate_managed_entitlement(
            session, organization_id=seeded["org"].id, estimated_cost_usd=Decimal("0.01")
        )
    assert "no BYOAI fallback" in exc.value.message


def test_error_normalization_maps_codes():
    from app.ai_adapters.base import error_from_normalized
    from app.ai_adapters.models import NormalizedProviderError

    err = error_from_normalized(NormalizedProviderError(
        code=ErrorCode.INVALID_CREDENTIALS,
        message="Provider rejected the credential",
        provider=ProviderType.OPENAI,
        status_code=401,
    ))
    assert err.status_code == 401
    assert err.code == ErrorCode.INVALID_CREDENTIALS

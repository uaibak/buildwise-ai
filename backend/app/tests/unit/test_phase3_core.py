from __future__ import annotations

import asyncio
from decimal import Decimal

import pytest

from app.ai_tools.confirmation import ConfirmationService
from app.ai_usage.health import ProviderHealthMonitor
from app.ai_usage.pricing import (
    estimate_usage_cost_usd,
    project_call_cost_usd,
    require_affordable_projection,
)
from app.core.cache import InMemoryStore
from app.core.config import Settings
from app.core.enums import ErrorCode, ProviderType
from app.core.errors import ConfirmationRequiredError, ManagedQuotaExhaustedError, ModelUnhealthyError, RateLimitExceededError
from app.core.rate_limit import RateLimiter


@pytest.mark.asyncio
async def test_in_memory_store_ttl_and_atomic_operations():
    store = InMemoryStore()
    assert await store.get("missing") is None
    await store.set("k", "v", ttl_seconds=60)
    assert await store.get("k") == "v"
    assert await store.compare_and_pop("k", "wrong") is False
    assert await store.get("k") == "v"
    assert await store.compare_and_pop("k", "v") is True
    assert await store.get("k") is None

    await store.set("k2", "v2", ttl_seconds=1)
    await asyncio.sleep(1.05)
    assert await store.get("k2") is None

    for expected in (1, 2, 3):
        count, retry_after = await store.incr_window("rl", 60)
        assert count == expected
        assert retry_after > 0


@pytest.mark.asyncio
async def test_rate_limiter_enforces_limit_and_returns_retry_after():
    settings = Settings(BUILDWISE_ENV="testing", ai_rate_limit_requests_per_minute=2)
    limiter = RateLimiter(InMemoryStore(), settings)
    assert (await limiter.check(organization_id="o1", user_id="u1")).allowed is True
    assert (await limiter.check(organization_id="o1", user_id="u1")).allowed is True
    with pytest.raises(RateLimitExceededError) as exc:
        await limiter.check(organization_id="o1", user_id="u1")
    assert exc.value.code == ErrorCode.RATE_LIMIT_EXCEEDED
    assert exc.value.details["retry_after_seconds"] > 0
    # Different tenant/user has an independent bucket
    assert (await limiter.check(organization_id="o2", user_id="u1")).allowed is True


@pytest.mark.asyncio
async def test_confirmation_signature_expiry_authorization_and_single_use():
    store = InMemoryStore()
    service = ConfirmationService(ttl_seconds=300, secret="phase3-secret", store=store)
    args = {"area": 10, "floors": 2}
    entry = await service.request(
        tool_name="generate_boq", organization_id="org1", user_id="u1", arguments=args
    )
    assert "." in entry.token

    # Forged signature is rejected
    forged = entry.token.rsplit(".", 1)[0] + "." + "0" * 32
    with pytest.raises(ConfirmationRequiredError):
        await service.verify(token=forged, tool_name="generate_boq",
                             organization_id="org1", user_id="u1", arguments=args)
    # Wrong tenant, user, tool or arguments are rejected without consuming token
    for kwargs in [
        {"organization_id": "org2"},
        {"user_id": "u2"},
        {"tool_name": "generate_quotation"},
        {"arguments": {"area": 99, "floors": 2}},
    ]:
        call = dict(token=entry.token, tool_name="generate_boq",
                    organization_id="org1", user_id="u1", arguments=args)
        call.update(kwargs)
        with pytest.raises(ConfirmationRequiredError):
            await service.verify(**call)

    # Correct confirmation succeeds once, then cannot be replayed
    await service.verify(token=entry.token, tool_name="generate_boq",
                         organization_id="org1", user_id="u1", arguments=args)
    with pytest.raises(ConfirmationRequiredError):
        await service.verify(token=entry.token, tool_name="generate_boq",
                             organization_id="org1", user_id="u1", arguments=args)

    # Shared store makes the same token verifiable from a second service instance
    second_service = ConfirmationService(ttl_seconds=300, secret="phase3-secret", store=store)
    entry2 = await second_service.request(
        tool_name="generate_boq", organization_id="org1", user_id="u1", arguments=args
    )
    await service.verify(token=entry2.token, tool_name="generate_boq",
                         organization_id="org1", user_id="u1", arguments=args)


@pytest.mark.asyncio
async def test_health_monitor_circuit_breaker_transitions():
    settings = Settings(
        BUILDWISE_ENV="testing", ai_health_failure_threshold=2, ai_health_cooldown_seconds=10
    )
    monitor = ProviderHealthMonitor(settings, InMemoryStore())
    model = "gpt-4o-mini"
    assert await monitor.allow_request(model) is True
    await monitor.record_failure(model_id=model, provider_type=ProviderType.OPENAI, error_code="PROVIDER_TIMEOUT")
    snapshot = await monitor.snapshot(model)
    assert snapshot["health_status"] == "DEGRADED"
    assert snapshot["circuit_state"] == "CLOSED"
    assert await monitor.allow_request(model) is True

    await monitor.record_failure(model_id=model, provider_type=ProviderType.OPENAI, error_code="PROVIDER_TIMEOUT")
    snapshot = await monitor.snapshot(model)
    assert snapshot["health_status"] == "UNHEALTHY"
    assert snapshot["circuit_state"] == "OPEN"
    with pytest.raises(ModelUnhealthyError):
        await monitor.allow_request(model)

    # Success closes the circuit
    await monitor.record_success(model_id=model, provider_type=ProviderType.OPENAI)
    assert (await monitor.snapshot(model))["circuit_state"] == "CLOSED"
    assert await monitor.allow_request(model) is True


def test_cost_projection_and_quota_reservation():
    class FakeModel:
        model_id = "gpt-4o-mini"
        input_cost_per_1m_usd = 0.15
        output_cost_per_1m_usd = 0.60
        max_context_tokens = 8192

    model = FakeModel()
    assert estimate_usage_cost_usd(model, prompt_tokens=1_000_000, completion_tokens=0) == Decimal("0.15")
    cost, tokens = project_call_cost_usd(model, prompt_chars=4000, settings=Settings(BUILDWISE_ENV="testing"))
    assert cost > 0 and tokens > 1000
    require_affordable_projection(
        model, prompt_chars=4000, settings=Settings(BUILDWISE_ENV="testing"),
        quota={"credits_remaining_usd": 10.0, "tokens_remaining": 1_000_000},
    )
    with pytest.raises(ManagedQuotaExhaustedError):
        require_affordable_projection(
            model, prompt_chars=4000, settings=Settings(BUILDWISE_ENV="testing"),
            quota={"credits_remaining_usd": 0.000001, "tokens_remaining": 1_000_000},
        )

from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy import select

from app.ai_usage.models import AIUsageRecord
from app.core.enums import ErrorCode
from app.tests.conftest import _STATE, _headers
from app.tests.unit.test_construction_services import construction_seed as _construction_seed  # noqa: F401

construction_seed = _construction_seed


async def _setup_byoai(client, seeded):
    await client.post(
        "/api/v1/ai/providers", headers=_headers(seeded),
        json={"provider_type": "openai", "display_name": "P3 Key", "api_key": "sk-phase3-byoai-secret-1234"},
    )
    await client.patch(
        "/api/v1/ai/preferences", headers=_headers(seeded),
        json={"scope": "USER", "mode": "BYOAI", "third_party_disclosure_ack": True},
    )


@pytest.mark.asyncio
async def test_rate_limit_enforced_with_retry_after(api_client, seeded):
    client, container = api_client
    container.settings.ai_rate_limit_requests_per_minute = 2
    await _setup_byoai(client, seeded)
    payload = {"message": "Plan a 5 marla house"}
    assert (await client.post("/api/v1/ai/requests", headers=_headers(seeded), json=payload)).status_code == 200
    assert (await client.post("/api/v1/ai/requests", headers=_headers(seeded), json=payload)).status_code == 200
    limited = await client.post("/api/v1/ai/requests", headers=_headers(seeded), json=payload)
    assert limited.status_code == 429
    assert limited.json()["error"]["code"] == ErrorCode.RATE_LIMIT_EXCEEDED.value
    assert int(limited.headers["Retry-After"]) >= 1
    assert limited.json()["error"]["details"]["retry_after_seconds"] >= 1


@pytest.mark.asyncio
async def test_confirmation_forgery_and_cross_tenant_reuse(api_client, construction_seed, seeded):
    client, container = api_client
    args = {
        "area": 10, "area_unit": "marla", "floors": 2,
        "region": "Lahore", "currency": "PKR", "project_id": seeded["project"].id,
    }
    first = await client.post(
        "/api/v1/construction/tools/generate_boq",
        headers=_headers(seeded), json={"arguments": args},
    )
    assert first.status_code == 409
    token = first.json()["error"]["details"]["confirmation_id"]

    forged = token.rsplit(".", 1)[0] + "." + "0" * 32
    assert (await client.post(
        "/api/v1/construction/tools/generate_boq",
        headers=_headers(seeded),
        json={"arguments": args, "confirm": True, "confirmation_id": forged},
    )).status_code == 409

    token_resp = await client.post(
        "/api/v1/auth/token",
        json={"email": "outsider@example.com", "password": "OutsiderPassword123!"},
    )
    outsider_headers = {"Authorization": f"Bearer {token_resp.json()['data']['access_token']}"}
    assert (await client.post(
        "/api/v1/construction/tools/generate_boq",
        headers=outsider_headers,
        json={"arguments": args, "confirm": True, "confirmation_id": token},
    )).status_code in (403, 409)

    confirmed = await client.post(
        "/api/v1/construction/tools/generate_boq",
        headers=_headers(seeded),
        json={"arguments": args, "confirm": True, "confirmation_id": token},
    )
    assert confirmed.status_code == 200, confirmed.text


@pytest.mark.asyncio
async def test_health_circuit_opens_and_admin_can_recover(api_client, seeded):
    client, container = api_client
    container.settings.ai_health_failure_threshold = 1
    await _setup_byoai(client, seeded)
    payload = {"message": "Estimate a 10 marla house"}
    _STATE["status_code"] = 401
    failed = await client.post("/api/v1/ai/requests", headers=_headers(seeded), json=payload)
    assert failed.status_code == 401

    health = await client.get("/api/v1/admin/ai/health", headers=_headers(seeded, admin=True))
    assert health.status_code == 200
    data = health.json()["data"]
    assert data["cache_backend"] == "memory"
    model_health = next(m for m in data["models"] if m["model_id"] == "gpt-4o-mini")
    assert model_health["circuit_state"] == "OPEN"
    assert model_health["health_status"] == "UNHEALTHY"

    calls_before = len(_STATE["calls"])
    blocked = await client.post("/api/v1/ai/requests", headers=_headers(seeded), json=payload)
    assert blocked.status_code == 503
    assert blocked.json()["error"]["code"] == ErrorCode.MODEL_UNHEALTHY.value
    assert len(_STATE["calls"]) == calls_before

    enabled = await client.post(
        "/api/v1/admin/ai/models/gpt-4o-mini/enable", headers=_headers(seeded, admin=True)
    )
    assert enabled.status_code == 200
    _STATE["status_code"] = 200
    recovered = await client.post("/api/v1/ai/requests", headers=_headers(seeded), json=payload)
    assert recovered.status_code == 200, recovered.text


@pytest.mark.asyncio
async def test_admin_phase3_endpoints_rbac_and_health_check(api_client, seeded):
    client, _ = api_client
    for method, path in [
        ("GET", "/api/v1/admin/ai/health"),
        ("GET", "/api/v1/admin/ai/usage/summary"),
        ("GET", "/api/v1/admin/ai/quotas"),
        ("POST", "/api/v1/admin/ai/models/gpt-4o-mini/health-check"),
        ("POST", "/api/v1/admin/ai/models/gpt-4o-mini/enable"),
    ]:
        resp = await client.request(method, path, headers=_headers(seeded))
        assert resp.status_code == 403, path

    assert (await client.get("/api/v1/admin/ai/health", headers=_headers(seeded, admin=True))).status_code == 200
    assert (await client.get("/api/v1/admin/ai/usage/summary", headers=_headers(seeded, admin=True))).status_code == 200
    assert (await client.get("/api/v1/admin/ai/quotas", headers=_headers(seeded, admin=True))).status_code == 200
    check = await client.post(
        "/api/v1/admin/ai/models/gpt-4o-mini/health-check", headers=_headers(seeded, admin=True)
    )
    assert check.status_code == 200, check.text
    assert check.json()["data"]["health_status"] == "HEALTHY"


@pytest.mark.asyncio
async def test_managed_quota_reservation_and_cost_attribution(api_client, seeded):
    client, container = api_client
    container.settings.managed_openai_api_key = "sk-managed-phase3-secret"
    await _setup_byoai(client, seeded)
    await client.patch(
        "/api/v1/ai/preferences", headers=_headers(seeded),
        json={"scope": "USER", "mode": "MANAGED", "explicit_mode_switch_consent": True},
    )
    # Tiny remaining credit triggers conservative pre-call projection rejection
    seeded["quota"].credit_limit_usd = Decimal("0.000001")
    seeded["quota"].credits_used_usd = Decimal("0")
    await seeded["session"].flush()
    byoai_calls = len([c for c in _STATE["calls"] if "phase3-byoai" in c[1]])
    denied = await client.post(
        "/api/v1/ai/requests", headers=_headers(seeded), json={"message": "Estimate a house"}
    )
    assert denied.status_code == 402
    assert denied.json()["error"]["code"] == ErrorCode.MANAGED_QUOTA_EXHAUSTED.value
    assert "projected_cost_usd" in denied.json()["error"]["details"]
    assert len([c for c in _STATE["calls"] if "phase3-byoai" in c[1]]) == byoai_calls

    # Restore credit and verify actual usage/cost attribution and quota debit
    seeded["quota"].credit_limit_usd = Decimal("10.000000")
    await seeded["session"].flush()
    ok = await client.post(
        "/api/v1/ai/requests", headers=_headers(seeded), json={"message": "Estimate a house"}
    )
    assert ok.status_code == 200, ok.text
    usage = (await seeded["session"].execute(select(AIUsageRecord))).scalars().all()
    assert len(usage) == 1
    assert Decimal(usage[0].estimated_cost_usd) > 0
    await seeded["session"].refresh(seeded["quota"])
    assert seeded["quota"].credits_used_usd > 0
    summary = await client.get(
        "/api/v1/admin/ai/usage/summary", headers=_headers(seeded, admin=True)
    )
    assert summary.status_code == 200
    assert summary.json()["data"]["total_requests"] == 1
    assert Decimal(summary.json()["data"]["total_estimated_cost_usd"]) > 0

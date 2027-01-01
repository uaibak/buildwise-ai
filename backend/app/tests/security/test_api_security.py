from __future__ import annotations

from decimal import Decimal

import pytest

from app.core.enums import ErrorCode

from app.tests.conftest import _STATE, _headers


@pytest.mark.asyncio
async def test_provider_creation_never_exposes_secret(api_client, seeded):
    client, container = api_client
    secret = "sk-proj-BUILDWISESECRET9876543210"
    response = await client.post(
        "/api/v1/ai/providers",
        headers=_headers(seeded),
        json={
            "provider_type": "openai",
            "display_name": "My OpenAI",
            "api_key": secret,
            "model_id": "gpt-4o-mini",
        },
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["error"] is None
    data = body["data"]
    assert secret not in response.text
    assert "encrypted_secret" not in data
    assert "secret_ref" not in data
    assert "encryption_key_id" not in data
    assert data["masked_credential_hint"].startswith("•" * 8)
    assert data["status"] == "UNTESTED"

    from app.ai_orchestrator.models import AIProviderConnection
    row = (
        await seeded["session"].get(AIProviderConnection, data["id"])
    )
    assert secret not in row.encrypted_secret
    assert container.encryption.decrypt_secret(
        row.encrypted_secret,
        organization_id=seeded["org"].id,
        connection_id=row.id,
    ) == secret


@pytest.mark.asyncio
async def test_byoai_failure_never_switches_to_managed(api_client, seeded):
    client, container = api_client
    created = await client.post(
        "/api/v1/ai/providers",
        headers=_headers(seeded),
        json={"provider_type": "openai", "display_name": "Bad Key", "api_key": "sk-invalid-key-12345678"},
    )
    conn_id = created.json()["data"]["id"]
    container.settings.managed_openai_api_key = "sk-buildwise-managed-secret"
    _STATE["status_code"] = 401

    test_resp = await client.post(
        f"/api/v1/ai/providers/{conn_id}/test", headers=_headers(seeded)
    )
    assert test_resp.json()["data"]["status"] == "INVALID"

    # Set effective mode to BYOAI explicitly (first switch from default BYOAI needs no consent)
    pref = await client.patch(
        "/api/v1/ai/preferences",
        headers=_headers(seeded),
        json={"scope": "USER", "mode": "BYOAI", "provider_connection_id": conn_id,
              "third_party_disclosure_ack": True},
    )
    assert pref.status_code == 200, pref.text

    req = await client.post(
        "/api/v1/ai/requests",
        headers=_headers(seeded),
        json={"message": "Plan a 10 marla house in Lahore", "mode": "BYOAI"},
    )
    assert req.status_code == 401
    assert req.json()["error"]["code"] == ErrorCode.INVALID_CREDENTIALS.value
    assert all(key != "sk-buildwise-managed-secret" for _, key in _STATE["calls"])

    # Silent switch to MANAGED is forbidden
    switch = await client.post(
        "/api/v1/ai/requests",
        headers=_headers(seeded),
        json={"message": "Plan a house", "mode": "MANAGED"},
    )
    assert switch.status_code == 409
    assert switch.json()["error"]["code"] == ErrorCode.MODE_SWITCH_CONSENT_REQUIRED.value


@pytest.mark.asyncio
async def test_managed_quota_exhaustion_never_uses_byoai_key(api_client, seeded):
    client, container = api_client
    managed_key = "sk-buildwise-managed-quota-secret"
    container.settings.managed_openai_api_key = managed_key
    byoai_key = "sk-user-byoai-secret-12345"
    created = await client.post(
        "/api/v1/ai/providers",
        headers=_headers(seeded),
        json={"provider_type": "openai", "display_name": "User Key", "api_key": byoai_key},
    )
    conn_id = created.json()["data"]["id"]
    await client.patch(
        "/api/v1/ai/preferences",
        headers=_headers(seeded),
        json={"scope": "USER", "mode": "BYOAI", "provider_connection_id": conn_id,
              "third_party_disclosure_ack": True},
    )
    # Explicit switch to MANAGED
    await client.patch(
        "/api/v1/ai/preferences",
        headers=_headers(seeded),
        json={"scope": "USER", "mode": "MANAGED", "explicit_mode_switch_consent": True},
    )

    ok = await client.post(
        "/api/v1/ai/requests", headers=_headers(seeded),
        json={"message": "Estimate a 5 marla plot"},
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["data"]["classification"] == "PRELIMINARY"
    assert "not certified engineering assessments" in ok.json()["data"]["estimate_disclaimer"]
    assert ok.json()["data"]["third_party_disclosed"] is False
    assert _STATE["calls"][-1] == ("generate", managed_key)

    # Exhaust quota
    seeded["quota"].credits_used_usd = Decimal("10.000000")
    await seeded["session"].flush()
    calls_before = len(_STATE["calls"])
    exhausted = await client.post(
        "/api/v1/ai/requests", headers=_headers(seeded),
        json={"message": "Estimate another plot"},
    )
    assert exhausted.status_code == 402
    assert exhausted.json()["error"]["code"] == ErrorCode.MANAGED_QUOTA_EXHAUSTED.value
    assert len(_STATE["calls"]) == calls_before
    assert all(key != byoai_key for _, key in _STATE["calls"])


@pytest.mark.asyncio
async def test_tenant_isolation_admin_rbac_and_ssrf(api_client, seeded):
    client, container = api_client
    created = await client.post(
        "/api/v1/ai/providers", headers=_headers(seeded),
        json={"provider_type": "openai", "display_name": "Mine", "api_key": "sk-abcdefgh12345678"},
    )
    conn_id = created.json()["data"]["id"]

    # Get outsider token via auth endpoint
    token_resp = await client.post(
        "/api/v1/auth/token",
        json={"email": "outsider@example.com", "password": "OutsiderPassword123!"},
    )
    outsider_headers = {"Authorization": f"Bearer {token_resp.json()['data']['access_token']}"}
    outsider_org = token_resp.json()["data"]["organization_id"]
    outsider_headers["X-Organization-Id"] = outsider_org

    assert (await client.get("/api/v1/ai/providers", headers=outsider_headers)).json()["data"] == []
    assert (await client.delete(f"/api/v1/ai/providers/{conn_id}", headers=outsider_headers)).status_code == 404
    assert (await client.post(f"/api/v1/ai/providers/{conn_id}/test", headers=outsider_headers)).status_code == 404

    # RBAC: regular member cannot access admin endpoints
    assert (await client.get("/api/v1/admin/ai/providers", headers=_headers(seeded))).status_code == 403
    assert (await client.get("/api/v1/admin/ai/providers", headers=_headers(seeded, admin=True))).status_code == 200

    # SSRF protection on custom endpoint
    ssrf = await client.post(
        "/api/v1/ai/providers", headers=_headers(seeded),
        json={
            "provider_type": "custom_openai",
            "display_name": "Metadata",
            "api_key": "sk-abcdefgh12345678",
            "endpoint_url": "http://169.254.169.254/latest/meta-data",
        },
    )
    assert ssrf.status_code == 422
    assert ssrf.json()["error"]["code"] == ErrorCode.SSRF_BLOCKED.value


@pytest.mark.asyncio
async def test_streaming_endpoint(api_client, seeded):
    client, _ = api_client
    await client.post(
        "/api/v1/ai/providers", headers=_headers(seeded),
        json={"provider_type": "openai", "display_name": "Stream Key", "api_key": "sk-stream-12345678"},
    )
    await client.patch(
        "/api/v1/ai/preferences", headers=_headers(seeded),
        json={"scope": "USER", "mode": "BYOAI", "third_party_disclosure_ack": True},
    )
    response = await client.post(
        "/api/v1/ai/requests/stream", headers=_headers(seeded),
        json={"message": "Explain a BOQ"},
    )
    assert response.status_code == 200
    assert "text/event-stream" in response.headers["content-type"]
    assert "Deterministic BOQ only." in response.text

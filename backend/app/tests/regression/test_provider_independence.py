from __future__ import annotations

import pytest
from sqlalchemy import select

from app.ai_orchestrator.models import AIRequestRecord
from app.ai_usage.models import AIUsageRecord
from app.core.enums import AIMode, EstimateClassification
from app.db.audit import AuditLog
from app.tests.conftest import _headers


@pytest.mark.asyncio
async def test_byoai_and_managed_share_identical_deterministic_orchestration(api_client, seeded):
    """Phase 1 regression guard: orchestration determinism is provider/mode independent.

    Construction quantity and BOQ calculation regression (identical financial outputs
    across modes) is enforced in Phase 2 when the deterministic engine is implemented.
    """
    client, container = api_client
    container.settings.managed_openai_api_key = "sk-managed-regression-secret-12345"
    byoai_key = "sk-byoai-regression-secret-12345"
    await client.post(
        "/api/v1/ai/providers", headers=_headers(seeded),
        json={"provider_type": "openai", "display_name": "Regression BYOAI", "api_key": byoai_key},
    )
    payload = {"message": "10 marla residential plot in Lahore, 2 floors", "project_id": seeded["project"].id}
    results = {}
    for mode, consent in [(AIMode.BYOAI, False), (AIMode.MANAGED, True)]:
        patch = {"scope": "USER", "mode": mode.value, "third_party_disclosure_ack": True}
        if consent:
            patch["explicit_mode_switch_consent"] = True
        pref = await client.patch("/api/v1/ai/preferences", headers=_headers(seeded), json=patch)
        assert pref.status_code == 200, pref.text
        response = await client.post("/api/v1/ai/requests", headers=_headers(seeded), json=payload)
        assert response.status_code == 200, response.text
        results[mode] = response.json()["data"]

    byoai, managed = results[AIMode.BYOAI], results[AIMode.MANAGED]
    for field in ("content", "status", "classification", "estimate_disclaimer", "model_id",
                  "task_type", "provider_type", "usage"):
        assert byoai[field] == managed[field], field
    assert byoai["classification"] == EstimateClassification.PRELIMINARY.value
    assert byoai["third_party_disclosed"] is True
    assert managed["third_party_disclosed"] is False

    session = seeded["session"]
    records = (await session.execute(select(AIRequestRecord))).scalars().all()
    assert len(records) == 2
    assert records[0].prompt_version == records[1].prompt_version
    assert records[0].normalized_error_json == records[1].normalized_error_json is None
    usage = (await session.execute(select(AIUsageRecord))).scalars().all()
    assert len(usage) == 2
    assert usage[0].total_tokens == usage[1].total_tokens


@pytest.mark.asyncio
async def test_no_provider_secret_in_records_or_audit(api_client, seeded):
    client, _ = api_client
    secret = "sk-proj-REGRESSIONNEVERLOG1234567890"
    created = await client.post(
        "/api/v1/ai/providers", headers=_headers(seeded),
        json={"provider_type": "openai", "display_name": "Secret Scan", "api_key": secret},
    )
    assert created.status_code == 201
    req = await client.post(
        "/api/v1/ai/requests", headers=_headers(seeded),
        json={"message": "Estimate a 3 marla plot in Karachi"},
    )
    assert req.status_code == 200
    assert secret not in req.text

    session = seeded["session"]
    tables = (await session.execute(select(AuditLog))).scalars().all()
    requests = (await session.execute(select(AIRequestRecord))).scalars().all()
    usages = (await session.execute(select(AIUsageRecord))).scalars().all()
    assert all(secret not in str(t.metadata_json) for t in tables)
    assert all(secret not in str(r.normalized_error_json) for r in requests)
    assert all(secret not in str(u.normalized_error_json) for u in usages)

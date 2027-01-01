from __future__ import annotations

import ast
import json

import pytest

from app.estimation.config import ENGINE_VERSION, FORMULA_VERSION
from app.tests.conftest import _STATE, _headers
from app.tests.unit.test_construction_services import construction_seed as _construction_seed

construction_seed = _construction_seed


def _tool_result(content: str) -> dict:
    payload = ast.literal_eval(content.split("\n", 1)[1])
    results = payload["tool_results"]
    assert len(results) == 1
    return results[0]


@pytest.mark.asyncio
async def test_identical_deterministic_calculations_across_byoai_and_managed(
    api_client, construction_seed, seeded
):
    """Identical structured construction inputs must produce identical deterministic
    calculations under BYOAI and BuildWise-Managed AI regardless of provider credentials."""
    client, container = api_client
    managed_key = "sk-managed-equivalence-secret-12345"
    container.settings.managed_openai_api_key = managed_key
    created = await client.post(
        "/api/v1/ai/providers", headers=_headers(seeded),
        json={"provider_type": "openai", "display_name": "BYOAI Eq", "api_key": "sk-byoai-equivalence-secret-12345"},
    )
    conn_id = created.json()["data"]["id"]

    boq_args = {
        "area": 10, "area_unit": "marla", "floors": 2,
        "region": "Lahore", "currency": "PKR", "project_id": seeded["project"].id,
    }
    _STATE["tool_calls"] = [{
        "id": "call_boq", "name": "generate_boq", "arguments_json": json.dumps(boq_args)
    }]

    outputs = {}
    for mode, patch in [
        ("BYOAI", {"scope": "USER", "mode": "BYOAI", "provider_connection_id": conn_id,
                   "third_party_disclosure_ack": True}),
        ("MANAGED", {"scope": "USER", "mode": "MANAGED", "explicit_mode_switch_consent": True}),
    ]:
        pref = await client.patch("/api/v1/ai/preferences", headers=_headers(seeded), json=patch)
        assert pref.status_code == 200, pref.text
        first = await client.post(
            "/api/v1/ai/requests", headers=_headers(seeded),
            json={"message": "Generate BOQ", "project_id": seeded["project"].id},
        )
        assert first.status_code == 200, first.text
        confirmation_id = first.json()["data"]["pending_confirmation_id"]
        assert confirmation_id
        assert _tool_result(first.json()["data"]["content"])["status"] == "CONFIRMATION_REQUIRED"

        second = await client.post(
            "/api/v1/ai/requests", headers=_headers(seeded),
            json={"message": "Generate BOQ", "project_id": seeded["project"].id,
                  "confirm_tools": True, "confirmation_id": confirmation_id},
        )
        assert second.status_code == 200, second.text
        tool_result = _tool_result(second.json()["data"]["content"])
        assert tool_result["status"] == "EXECUTED"
        outputs[mode] = tool_result["result"]

    byoai, managed = outputs["BYOAI"], outputs["MANAGED"]
    assert byoai["totals"] == managed["totals"]
    assert byoai["lines"] == managed["lines"]
    assert byoai["engine_version"] == managed["engine_version"] == ENGINE_VERSION
    assert byoai["formula_version"] == managed["formula_version"] == FORMULA_VERSION
    assert byoai["classification"] == managed["classification"] == "PRELIMINARY"
    assert byoai["totals"]["pricing_complete"] is True
    # Provider key used for BYOAI vs Managed must differ; calculation must not.
    keys = [key for _, key in _STATE["calls"] if key]
    assert any("byoai-equivalence" in key for key in keys)
    assert any("managed-equivalence" in key for key in keys)

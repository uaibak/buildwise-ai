from __future__ import annotations

import json

import pytest
import pytest_asyncio
from sqlalchemy import select

from app.core.enums import ErrorCode
from app.estimation.models import BOQRecord
from app.tests.conftest import _STATE, _headers
from app.tests.unit.test_construction_services import construction_seed as _construction_seed

construction_seed = _construction_seed


@pytest_asyncio.fixture(autouse=True)
async def _bind_project_id(seeded):
    BOQ_ARGS["project_id"] = seeded["project"].id


BOQ_ARGS = {
    "area": 10, "area_unit": "marla", "floors": 2,
    "region": "Lahore", "currency": "PKR",
}



@pytest.mark.asyncio
async def test_allowlist_and_tool_permissions(api_client, seeded):
    client, _ = api_client
    listed = await client.get("/api/v1/construction/tools", headers=_headers(seeded))
    assert listed.status_code == 200
    names = {tool["name"] for tool in listed.json()["data"]}
    assert names == {
        "get_project_details", "get_material_catalogue", "search_regional_prices",
        "calculate_construction_quantities", "generate_boq", "compare_materials",
        "calculate_budget_scenarios", "generate_quotation",
    }
    denied = await client.post(
        "/api/v1/construction/tools/execute_arbitrary_sql",
        headers=_headers(seeded), json={"arguments": {"sql": "DROP TABLE users"}},
    )
    assert denied.status_code == 403
    assert denied.json()["error"]["code"] == ErrorCode.TOOL_NOT_ALLOWED.value

    # Viewer role lacks PROJECT_WRITE and cannot invoke state-changing BOQ tools
    from app.core.security import create_access_token
    from app.users.models import User
    viewer = User(
        email="viewer@example.com", full_name="Viewer",
        password_hash=seeded["user"].password_hash,
    )
    seeded["session"].add(viewer)
    await seeded["session"].flush()
    from app.organizations.models import OrganizationMember
    from app.core.enums import Role
    seeded["session"].add(OrganizationMember(
        organization_id=seeded["org"].id, user_id=viewer.id, role=Role.VIEWER
    ))
    await seeded["session"].flush()
    vtoken = create_access_token(
        subject=viewer.id, settings=seeded["settings"],
        extra_claims={"org_id": seeded["org"].id, "role": "VIEWER"},
    )
    vresp = await client.post(
        "/api/v1/construction/tools/generate_boq",
        headers={"Authorization": f"Bearer {vtoken}"},
        json={"arguments": BOQ_ARGS, "confirm": True},
    )
    assert vresp.status_code == 403
    assert vresp.json()["error"]["code"] == ErrorCode.TOOL_NOT_ALLOWED.value


@pytest.mark.asyncio
async def test_confirmation_gate_before_saving_boq(api_client, construction_seed, seeded):
    client, _ = api_client
    before = (await seeded["session"].execute(select(BOQRecord))).scalars().all()
    assert before == []

    first = await client.post(
        "/api/v1/construction/tools/generate_boq",
        headers=_headers(seeded), json={"arguments": BOQ_ARGS},
    )
    assert first.status_code == 409
    assert first.json()["error"]["code"] == ErrorCode.CONFIRMATION_REQUIRED.value
    confirmation_id = first.json()["error"]["details"]["confirmation_id"]
    assert confirmation_id
    assert (await seeded["session"].execute(select(BOQRecord))).scalars().all() == []

    # Tampered arguments must not validate against the issued confirmation
    tampered = await client.post(
        "/api/v1/construction/tools/generate_boq",
        headers=_headers(seeded),
        json={"arguments": {**BOQ_ARGS, "floors": 3}, "confirm": True, "confirmation_id": confirmation_id},
    )
    assert tampered.status_code == 409, tampered.text
    assert (await seeded["session"].execute(select(BOQRecord))).scalars().all() == []

    confirmed = await client.post(
        "/api/v1/construction/tools/generate_boq",
        headers=_headers(seeded),
        json={"arguments": BOQ_ARGS, "confirm": True, "confirmation_id": confirmation_id},
    )
    assert confirmed.status_code == 200, confirmed.text
    boq = confirmed.json()["data"]
    assert boq["boq_record_id"]
    assert boq["totals"]["pricing_complete"] is True
    assert boq["classification"] == "PRELIMINARY"

    # Confirmation token is single-use
    replay = await client.post(
        "/api/v1/construction/tools/generate_boq",
        headers=_headers(seeded),
        json={"arguments": BOQ_ARGS, "confirm": True, "confirmation_id": confirmation_id},
    )
    assert replay.status_code == 409


@pytest.mark.asyncio
async def test_tenant_isolation_for_construction_data(api_client, construction_seed, seeded):
    client, _ = api_client
    token_resp = await client.post(
        "/api/v1/auth/token",
        json={"email": "outsider@example.com", "password": "OutsiderPassword123!"},
    )
    outsider_headers = {"Authorization": f"Bearer {token_resp.json()['data']['access_token']}"}

    assert (await client.get("/api/v1/construction/catalogue", headers=outsider_headers)).json()["data"]["count"] == 0
    assert (await client.get("/api/v1/construction/prices", headers=outsider_headers)).json()["data"]["prices"] == []
    assert (await client.get(
        f"/api/v1/construction/projects/{seeded['project'].id}/specifications", headers=outsider_headers
    )).status_code == 403
    assert (await client.get(
        f"/api/v1/construction/projects/{seeded['project'].id}/boqs", headers=outsider_headers
    )).json()["data"] == []
    assert (await client.post(
        "/api/v1/construction/tools/get_project_details",
        headers=outsider_headers,
        json={"arguments": {"project_id": seeded["project"].id}},
    )).status_code == 403
    assert (await client.post(
        "/api/v1/construction/tools/calculate_construction_quantities",
        headers=outsider_headers,
        json={"arguments": {"area": 10, "area_unit": "marla", "project_id": seeded["project"].id}},
    )).status_code == 403


@pytest.mark.asyncio
async def test_ai_tool_call_requires_confirmation_and_rejects_unknown_tools(api_client, construction_seed, seeded):
    client, _ = api_client
    await client.post(
        "/api/v1/ai/providers", headers=_headers(seeded),
        json={"provider_type": "openai", "display_name": "Tool Key", "api_key": "sk-tool-12345678"},
    )
    await client.patch(
        "/api/v1/ai/preferences", headers=_headers(seeded),
        json={"scope": "USER", "mode": "BYOAI", "third_party_disclosure_ack": True},
    )
    _STATE["tool_calls"] = [{
        "id": "call_1", "name": "generate_boq",
        "arguments_json": json.dumps(BOQ_ARGS),
    }]

    first = await client.post(
        "/api/v1/ai/requests", headers=_headers(seeded),
        json={"message": "Generate the BOQ", "project_id": seeded["project"].id},
    )
    assert first.status_code == 200, first.text
    data = first.json()["data"]
    assert data["requires_confirmation"] is True
    assert data["pending_confirmation_id"]
    assert "CONFIRMATION_REQUIRED" in str(data["tool_results"] if "tool_results" in data else data["content"])
    assert (await seeded["session"].execute(select(BOQRecord))).scalars().all() == []

    second = await client.post(
        "/api/v1/ai/requests", headers=_headers(seeded),
        json={
            "message": "Generate the BOQ", "project_id": seeded["project"].id,
            "confirm_tools": True, "confirmation_id": data["pending_confirmation_id"],
        },
    )
    assert second.status_code == 200, second.text
    assert (await seeded["session"].execute(select(BOQRecord))).scalars().all() != []
    assert "EXECUTED" in str(second.json()["data"]["content"])

    _STATE["tool_calls"] = [{
        "id": "call_2", "name": "run_shell_command", "arguments_json": "{}"
    }]
    rejected = await client.post(
        "/api/v1/ai/requests", headers=_headers(seeded),
        json={"message": "Delete everything"},
    )
    assert rejected.status_code == 403
    assert rejected.json()["error"]["code"] == ErrorCode.TOOL_NOT_ALLOWED.value


@pytest.mark.asyncio
async def test_deterministic_calculations_available_during_provider_outage(api_client, construction_seed, seeded):
    client, _ = api_client
    _STATE["status_code"] = 401
    quantities = await client.post(
        "/api/v1/construction/tools/calculate_construction_quantities",
        headers=_headers(seeded),
        json={"arguments": {"area": 10, "area_unit": "marla", "floors": 2}},
    )
    assert quantities.status_code == 200
    assert quantities.json()["data"]["total_covered_area_sq_ft"] == "3539.2500"
    assert quantities.json()["data"]["classification"] == "PRELIMINARY"
    assert (await client.get("/api/v1/construction/projects/" + seeded["project"].id + "/boqs", headers=_headers(seeded))).status_code == 200

from __future__ import annotations

import pytest

from app.tests.conftest import _headers


@pytest.mark.asyncio
async def test_projects_tenant_isolation(api_client, seeded):
    client, _ = api_client
    created = await client.post(
        "/api/v1/projects",
        headers=_headers(seeded),
        json={"name": "Lahore Villa", "region": "Lahore"},
    )
    assert created.status_code == 201, created.text
    project_id = created.json()["data"]["id"]
    assert created.json()["data"]["currency"] == "PKR"

    listed = await client.get("/api/v1/projects", headers=_headers(seeded))
    assert listed.status_code == 200
    assert any(p["id"] == project_id for p in listed.json()["data"])

    token_resp = await client.post(
        "/api/v1/auth/token",
        json={"email": "outsider@example.com", "password": "OutsiderPassword123!"},
    )
    outsider_headers = {"Authorization": f"Bearer {token_resp.json()['data']['access_token']}"}
    outsider_list = await client.get("/api/v1/projects", headers=outsider_headers)
    assert outsider_list.status_code == 200
    assert project_id not in [p["id"] for p in outsider_list.json()["data"]]

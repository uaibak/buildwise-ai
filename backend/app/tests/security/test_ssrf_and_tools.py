from __future__ import annotations

import pytest
from pydantic import BaseModel

from app.ai_tools.confirmation import ConfirmationService
from app.ai_tools.registry import ToolContext, ToolRegistry, ToolSpec
from app.core.enums import Permission
from app.core.errors import (
    ConfirmationRequiredError,
    SSRFBlockedError,
    ToolNotAllowedError,
)
from app.core.ssrf import SSRFValidator


def _validator(test_settings, *, resolver=None, production=False):
    settings = test_settings.model_copy(update={"environment": "production" if production else "testing"})
    return SSRFValidator(settings, resolver=resolver)


@pytest.mark.parametrize("url", [
    "http://169.254.169.254/latest/meta-data/iam/security-credentials/",
    "http://10.0.0.5/v1",
    "http://192.168.1.10/v1",
    "http://[fd00:ec2::254]/v1",
    "file:///etc/passwd",
    "https://user:pass@gateway.example.com/v1",
    "https://gateway.example.com/v1#fragment",
])
def test_ssrf_blocks_dangerous_endpoints(url, test_settings):
    validator = _validator(test_settings)
    with pytest.raises(SSRFBlockedError):
        validator.validate(url)


def test_ssrf_blocks_dns_rebinding_via_mixed_records(test_settings):
    validator = _validator(
        test_settings,
        resolver=lambda host: ["93.184.216.34", "169.254.169.254"],
    )
    with pytest.raises(SSRFBlockedError):
        validator.validate("https://gateway.example.com/v1")


def test_ssrf_blocks_http_in_production(test_settings):
    validator = _validator(
        test_settings,
        resolver=lambda host: ["93.184.216.34"],
        production=True,
    )
    assert validator.validate("https://gateway.example.com/v1").resolved_ip == "93.184.216.34"
    with pytest.raises(SSRFBlockedError):
        validator.validate("http://gateway.example.com/v1")


def test_ssrf_allows_explicitly_approved_local_endpoint(test_settings):
    validator = _validator(
        test_settings,
        resolver=lambda host: ["127.0.0.1"],
    )
    endpoint = validator.validate("http://localhost:11434/v1")
    assert endpoint.is_approved_local is True
    assert endpoint.resolved_ip == "127.0.0.1"


@pytest.mark.asyncio
async def test_tool_registry_allowlist_and_confirmation(seeded):
    class UpdateBOQArgs(BaseModel):
        project_id: str
        rate: float

    async def state_changing_handler(args: UpdateBOQArgs, context: ToolContext) -> dict:
        return {"updated": True, "project_id": args.project_id}

    registry = ToolRegistry(ConfirmationService())
    registry.register(ToolSpec(
        name="apply_boq_rate",
        purpose="Apply a rate to a BOQ (requires confirmation)",
        input_schema=UpdateBOQArgs,
        handler=state_changing_handler,
        state_changing=True,
        required_permission=Permission.PROJECT_WRITE,
    ))
    ctx = ToolContext(
        organization_id=seeded["org"].id,
        user_id=seeded["user"].id,
        project_id=seeded["project"].id,
        session=seeded["session"],
        permissions=frozenset({Permission.AI_USE, Permission.PROJECT_WRITE}),
    )
    with pytest.raises(ToolNotAllowedError):
        await registry.execute("drop_all_tables", {}, ctx)

    args = {"project_id": seeded["project"].id, "rate": 4500.0}
    with pytest.raises(ConfirmationRequiredError) as exc:
        await registry.execute("apply_boq_rate", args, ctx)
    token = exc.value.details["confirmation_id"]

    # Wrong org cannot use the confirmation token
    wrong_org = ToolContext(
        organization_id=seeded["other_org"].id,
        user_id=seeded["user"].id,
        project_id=None,
        session=seeded["session"],
        permissions=frozenset({Permission.PROJECT_WRITE}),
        confirm=True,
        confirmation_token=token,
    )
    with pytest.raises(ConfirmationRequiredError):
        await registry.execute("apply_boq_rate", args, wrong_org)

    # Correct confirmation grants execution once
    confirmed = ToolContext(
        organization_id=seeded["org"].id,
        user_id=seeded["user"].id,
        project_id=seeded["project"].id,
        session=seeded["session"],
        permissions=frozenset({Permission.PROJECT_WRITE}),
        confirm=True,
        confirmation_token=token,
    )
    result = await registry.execute("apply_boq_rate", args, confirmed)
    assert result["updated"] is True
    # Token is single-use
    with pytest.raises(ConfirmationRequiredError):
        await registry.execute("apply_boq_rate", args, confirmed)

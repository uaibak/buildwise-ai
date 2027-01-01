from __future__ import annotations

import uuid

import pytest

from app.ai_tools.confirmation import ConfirmationService
from app.core.cache import build_cache
from app.core.errors import ConfirmationRequiredError, RateLimitExceededError
from app.core.rate_limit import RateLimiter


@pytest.mark.asyncio
async def test_redis_store_atomic_operations(test_settings):
    store = await build_cache(test_settings)
    if store.backend_name != "redis":
        pytest.skip("Redis not available")
    namespace = uuid.uuid4().hex[:12]
    try:
        assert await store.ping() is True
        key = f"itest:{namespace}:confirm"
        await store.set(key, "secret-value", 60)
        assert await store.get(key) == "secret-value"
        assert await store.compare_and_pop(key, "wrong") is False
        assert await store.compare_and_pop(key, "secret-value") is True
        assert await store.get(key) is None

        rl = RateLimiter(store, test_settings.model_copy(update={"ai_rate_limit_requests_per_minute": 2}))
        subject = f"itest-{namespace}"
        assert (await rl.check(organization_id=subject, user_id="u")).allowed is True
        assert (await rl.check(organization_id=subject, user_id="u")).allowed is True
        with pytest.raises(RateLimitExceededError):
            await rl.check(organization_id=subject, user_id="u")

        confirmations = ConfirmationService(secret="integration-secret", store=store)
        entry = await confirmations.request(
            tool_name="generate_boq",
            organization_id=subject,
            user_id="u",
            arguments={"area": 10},
        )
        await confirmations.verify(
            token=entry.token, tool_name="generate_boq",
            organization_id=subject, user_id="u", arguments={"area": 10},
        )
        with pytest.raises(ConfirmationRequiredError):
            await confirmations.verify(
                token=entry.token, tool_name="generate_boq",
                organization_id=subject, user_id="u", arguments={"area": 10},
            )
    finally:
        await store.delete(f"rl:ai_requests:{subject}:u")
        await store.close()

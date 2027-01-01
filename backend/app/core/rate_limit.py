from __future__ import annotations

from dataclasses import dataclass

from app.core.cache import KeyValueStore
from app.core.config import Settings
from app.core.errors import RateLimitExceededError


@dataclass(frozen=True)
class RateLimitDecision:
    allowed: bool
    remaining: int
    limit: int
    retry_after_seconds: int


class RateLimiter:
    """Fixed-window per-tenant/user rate limiting backed by the shared key-value store."""

    WINDOW_SECONDS = 60

    def __init__(self, store: KeyValueStore, settings: Settings) -> None:
        self._store = store
        self._settings = settings

    async def check(
        self,
        *,
        organization_id: str,
        user_id: str,
        scope: str = "ai_requests",
    ) -> RateLimitDecision:
        if not self._settings.ai_rate_limit_enabled:
            return RateLimitDecision(True, 0, 0, 0)
        limit = self._settings.ai_rate_limit_requests_per_minute
        key = f"rl:{scope}:{organization_id}:{user_id}"
        count, retry_after = await self._store.incr_window(key, self.WINDOW_SECONDS)
        remaining = max(0, limit - count)
        if count > limit:
            raise RateLimitExceededError(
                "AI request rate limit exceeded; retry shortly",
                details={
                    "scope": scope,
                    "limit": limit,
                    "window_seconds": self.WINDOW_SECONDS,
                    "retry_after_seconds": retry_after,
                },
            )
        return RateLimitDecision(True, remaining, limit, 0)


__all__ = ["RateLimitDecision", "RateLimiter"]

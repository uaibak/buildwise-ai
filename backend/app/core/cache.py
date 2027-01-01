from __future__ import annotations

import asyncio
import json
import time
from abc import ABC, abstractmethod
from typing import Any

from app.core.config import Settings
from app.core.logging import get_logger

logger = get_logger(__name__)


class KeyValueStore(ABC):
    """Minimal async key-value store shared by rate limiting, confirmations and health."""

    backend_name: str = "memory"

    @abstractmethod
    async def get(self, key: str) -> str | None: ...

    @abstractmethod
    async def set(self, key: str, value: str, ttl_seconds: int) -> None: ...

    @abstractmethod
    async def pop(self, key: str) -> str | None:
        """Atomically read and delete a key."""

    @abstractmethod
    async def compare_and_pop(self, key: str, expected: str) -> bool:
        """Delete a key only if its current value equals expected (single-use tokens)."""

    @abstractmethod
    async def delete(self, key: str) -> None: ...

    @abstractmethod
    async def incr_window(self, key: str, window_seconds: int) -> tuple[int, int]:
        """Atomically increment a fixed-window counter; return (count, retry_after_seconds)."""

    @abstractmethod
    async def ping(self) -> bool: ...

    async def close(self) -> None: ...


class InMemoryStore(KeyValueStore):
    """Process-local fallback used in testing and when Redis is unavailable."""

    backend_name = "memory"

    def __init__(self) -> None:
        self._data: dict[str, tuple[str, float]] = {}
        self._lock = asyncio.Lock()

    async def get(self, key: str) -> str | None:
        async with self._lock:
            entry = self._data.get(key)
            if entry is None:
                return None
            value, expires_at = entry
            if expires_at <= time.time():
                self._data.pop(key, None)
                return None
            return value

    async def set(self, key: str, value: str, ttl_seconds: int) -> None:
        async with self._lock:
            self._data[key] = (value, time.time() + ttl_seconds)

    async def pop(self, key: str) -> str | None:
        async with self._lock:
            entry = self._data.pop(key, None)
            if entry is None:
                return None
            value, expires_at = entry
            return value if expires_at > time.time() else None

    async def compare_and_pop(self, key: str, expected: str) -> bool:
        async with self._lock:
            entry = self._data.get(key)
            if entry is None or entry[1] <= time.time():
                self._data.pop(key, None)
                return False
            if entry[0] != expected:
                return False
            self._data.pop(key, None)
            return True

    async def delete(self, key: str) -> None:
        async with self._lock:
            self._data.pop(key, None)

    async def incr_window(self, key: str, window_seconds: int) -> tuple[int, int]:
        async with self._lock:
            now = time.time()
            entry = self._data.get(key)
            if entry is None or entry[1] <= now:
                count = 1
                expires_at = now + window_seconds
            else:
                count = int(entry[0]) + 1
                expires_at = entry[1]
            self._data[key] = (str(count), expires_at)
            return count, max(0, int(expires_at - now) + 1)

    async def ping(self) -> bool:
        return True


class RedisStore(KeyValueStore):
    """Redis-backed store with Lua scripts for atomic single-use and rate-limit operations."""

    backend_name = "redis"

    _POP_LUA = """
    local value = redis.call('GET', KEYS[1])
    if value then redis.call('DEL', KEYS[1]) end
    return value
    """
    _COMPARE_AND_POP_LUA = """
    if redis.call('GET', KEYS[1]) == ARGV[1] then
        redis.call('DEL', KEYS[1])
        return 1
    end
    return 0
    """
    _INCR_WINDOW_LUA = """
    local count = redis.call('INCR', KEYS[1])
    local ttl = redis.call('TTL', KEYS[1])
    if ttl < 0 then
        redis.call('EXPIRE', KEYS[1], ARGV[1])
        ttl = tonumber(ARGV[1])
    end
    return {count, ttl}
    """

    def __init__(self, url: str, prefix: str) -> None:
        import redis.asyncio as aioredis

        self._prefix = prefix
        self._client = aioredis.from_url(url, decode_responses=True, socket_connect_timeout=2)
        self._pop_script = self._client.register_script(self._POP_LUA)
        self._compare_pop_script = self._client.register_script(self._COMPARE_AND_POP_LUA)
        self._incr_script = self._client.register_script(self._INCR_WINDOW_LUA)

    def _k(self, key: str) -> str:
        return f"{self._prefix}{key}"

    async def get(self, key: str) -> str | None:
        return await self._client.get(self._k(key))

    async def set(self, key: str, value: str, ttl_seconds: int) -> None:
        await self._client.set(self._k(key), value, ex=ttl_seconds)

    async def pop(self, key: str) -> str | None:
        result = await self._pop_script(keys=[self._k(key)])
        return str(result) if result is not None else None

    async def compare_and_pop(self, key: str, expected: str) -> bool:
        result = await self._compare_pop_script(keys=[self._k(key)], args=[expected])
        return bool(int(result))

    async def delete(self, key: str) -> None:
        await self._client.delete(self._k(key))

    async def incr_window(self, key: str, window_seconds: int) -> tuple[int, int]:
        count, ttl = await self._incr_script(keys=[self._k(key)], args=[window_seconds])
        return int(count), max(0, int(ttl))

    async def ping(self) -> bool:
        return bool(await self._client.ping())

    async def close(self) -> None:
        await self._client.aclose()


async def build_cache(settings: Settings, *, force_memory: bool = False) -> KeyValueStore:
    """Connect to Redis when available; degrade gracefully to an in-memory store."""
    if not force_memory:
        try:
            store = RedisStore(settings.redis_url, settings.redis_prefix)
            if await store.ping():
                return store
            await store.close()
        except Exception as exc:  # noqa: BLE001 - infra outage must not break deterministic features
            logger.warning("redis_unavailable_using_memory", reason=type(exc).__name__)
    return InMemoryStore()


def decode_json(raw: str | None) -> dict[str, Any] | None:
    if not raw:
        return None
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None

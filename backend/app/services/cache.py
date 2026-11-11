"""Small JSON cache used by the real data providers.

`stale_ok` lets a provider serve an EXPIRED entry when the upstream API is down ("stale-if-error"). The caller must
label such data as cached and show its age: the cache never hides how old something is. A cache failure is never
fatal: Redis errors are logged and treated as a miss, because a dead cache must not take the application down.
"""

from __future__ import annotations

import json
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.logging import get_logger

logger = get_logger(__name__)

STALE_GRACE_SECONDS = 7 * 24 * 3600   # how long past its TTL an entry is kept for stale-if-error


@dataclass(frozen=True)
class CacheHit:
    value: Any
    stored_at: float          # unix seconds when it was stored
    fresh: bool               # False = past its TTL (only returned when stale_ok=True)


class JsonCache(Protocol):
    async def get(self, key: str, *, stale_ok: bool = False) -> CacheHit | None: ...

    async def set(self, key: str, value: Any, ttl_seconds: int) -> float:
        """Store `value`; returns the stored-at timestamp, so a fresh result and its later cache hits share one time."""
        ...


class MemoryCache:
    """Process-local TTL cache with a size cap (oldest entries leave first). Used in tests and when Redis is absent."""

    def __init__(self, *, max_entries: int = 1024, clock: Callable[[], float] = time.time) -> None:
        self._items: OrderedDict[str, tuple[str, float, float]] = OrderedDict()
        self._max = max_entries
        self._clock = clock

    async def get(self, key: str, *, stale_ok: bool = False) -> CacheHit | None:
        entry = self._items.get(key)
        if entry is None:
            return None
        raw, stored_at, expires_at = entry
        now = self._clock()
        fresh = now < expires_at
        if not fresh and (not stale_ok or now > expires_at + STALE_GRACE_SECONDS):
            return None
        return CacheHit(json.loads(raw), stored_at, fresh)

    async def set(self, key: str, value: Any, ttl_seconds: int) -> float:
        now = self._clock()
        self._items[key] = (json.dumps(value), now, now + ttl_seconds)
        self._items.move_to_end(key)
        while len(self._items) > self._max:
            self._items.popitem(last=False)
        return now


class RedisCache:
    """Redis-backed cache shared by all API/worker processes. Fails OPEN (a miss), never raises."""

    def __init__(self, redis: Redis, *, prefix: str = "cache:", clock: Callable[[], float] = time.time) -> None:
        self._redis = redis
        self._prefix = prefix
        self._clock = clock

    async def get(self, key: str, *, stale_ok: bool = False) -> CacheHit | None:
        try:
            raw = await self._redis.get(self._prefix + key)
        except RedisError as exc:
            logger.warning("cache_unavailable", op="get", error=type(exc).__name__)
            return None
        if raw is None:
            return None
        try:
            envelope = json.loads(raw)
            stored_at, expires_at, value = float(envelope["t"]), float(envelope["x"]), envelope["v"]
        except (ValueError, KeyError, TypeError):
            return None                                           # corrupt entry: treat as a miss
        fresh = self._clock() < expires_at
        if not fresh and not stale_ok:
            return None
        return CacheHit(value, stored_at, fresh)

    async def set(self, key: str, value: Any, ttl_seconds: int) -> float:
        now = self._clock()
        envelope = json.dumps({"t": now, "x": now + ttl_seconds, "v": value})
        try:
            await self._redis.set(self._prefix + key, envelope, ex=ttl_seconds + STALE_GRACE_SECONDS)
        except RedisError as exc:
            logger.warning("cache_unavailable", op="set", error=type(exc).__name__)
        return now

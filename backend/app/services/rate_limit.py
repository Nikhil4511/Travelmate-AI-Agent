"""Fixed-window rate limiter on Redis. Fails CLOSED: if Redis is unreachable, the request is refused.

Used on authentication endpoints where letting traffic through unchecked would disable brute-force protection.
"""

from __future__ import annotations

from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.exceptions import RateLimited, ServiceUnavailable
from app.core.logging import get_logger

logger = get_logger(__name__)


class RateLimiter:
    def __init__(self, redis: Redis) -> None:
        self._redis = redis

    async def check(self, key: str, *, limit: int, window_seconds: int) -> None:
        """Count one hit for `key`; raise RateLimited once `limit` hits occur within the window."""
        redis_key = f"rl:{key}"
        try:
            count = await self._redis.incr(redis_key)
            if count == 1 or await self._redis.ttl(redis_key) == -1:
                await self._redis.expire(redis_key, window_seconds)  # also heals a key that lost its TTL
            if count > limit:
                retry_after = max(await self._redis.ttl(redis_key), 1)
                raise RateLimited(details={"retry_after_seconds": retry_after})
        except RedisError as exc:
            logger.error("rate_limiter_unavailable", error=type(exc).__name__)
            raise ServiceUnavailable() from exc

    async def reset(self, key: str) -> None:
        try:
            await self._redis.delete(f"rl:{key}")
        except RedisError as exc:
            logger.error("rate_limiter_reset_failed", error=type(exc).__name__)

    async def bump(self, key: str, *, ttl_seconds: int) -> int:
        """Increment a plain counter that expires `ttl_seconds` after its latest increment; returns the new value.

        Best effort: if Redis is down this returns 1 (the mildest penalty) instead of failing the request.
        """
        redis_key = f"rl:{key}"
        try:
            count = int(await self._redis.incr(redis_key))
            await self._redis.expire(redis_key, ttl_seconds)
            return count
        except RedisError as exc:
            logger.error("rate_limiter_bump_failed", error=type(exc).__name__)
            return 1

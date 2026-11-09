import asyncio

import pytest
from redis.asyncio import Redis

from app.core.exceptions import RateLimited, ServiceUnavailable
from app.services.rate_limit import RateLimiter

pytestmark = pytest.mark.integration


@pytest.fixture
async def redis(redis_url):
    client = Redis.from_url(redis_url)
    await client.flushdb()
    yield client
    await client.aclose()


async def test_allows_up_to_limit_then_blocks_with_retry_after(redis):
    rl = RateLimiter(redis)
    for _ in range(3):
        await rl.check("ip:1.2.3.4", limit=3, window_seconds=30)
    with pytest.raises(RateLimited) as exc:
        await rl.check("ip:1.2.3.4", limit=3, window_seconds=30)
    assert 1 <= exc.value.details["retry_after_seconds"] <= 30


async def test_keys_are_independent(redis):
    rl = RateLimiter(redis)
    await rl.check("a", limit=1, window_seconds=30)
    await rl.check("b", limit=1, window_seconds=30)


async def test_window_expires(redis):
    rl = RateLimiter(redis)
    await rl.check("w", limit=1, window_seconds=1)
    with pytest.raises(RateLimited):
        await rl.check("w", limit=1, window_seconds=1)
    await asyncio.sleep(1.2)
    await rl.check("w", limit=1, window_seconds=1)


async def test_key_that_lost_its_ttl_is_healed(redis):
    rl = RateLimiter(redis)
    await redis.set("rl:orphan", 5)  # simulates a crash between INCR and EXPIRE
    with pytest.raises(RateLimited):
        await rl.check("orphan", limit=3, window_seconds=30)
    assert await redis.ttl("rl:orphan") > 0


async def test_fails_closed_when_redis_is_down():
    dead = Redis.from_url("redis://127.0.0.1:1/0", socket_connect_timeout=0.5)
    with pytest.raises(ServiceUnavailable):
        await RateLimiter(dead).check("x", limit=1, window_seconds=30)
    await dead.aclose()

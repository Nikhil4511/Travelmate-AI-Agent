"""Dependency health probes used by the readiness endpoint."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.logging import get_logger

logger = get_logger(__name__)


@dataclass(frozen=True)
class ComponentHealth:
    name: str
    ok: bool
    latency_ms: float
    detail: str | None = None


async def _probe(
    name: str,
    action: Callable[[], Awaitable[None]],
    limit_seconds: float,
    expected: tuple[type[BaseException], ...],
) -> ComponentHealth:
    start = time.perf_counter()
    try:
        async with asyncio.timeout(limit_seconds):
            await action()
    except expected as exc:
        elapsed = round((time.perf_counter() - start) * 1000, 1)
        # Log the exception class only: driver messages can contain hostnames or credentials.
        logger.warning("health_probe_failed", component=name, error_type=type(exc).__name__)
        return ComponentHealth(name=name, ok=False, latency_ms=elapsed, detail=type(exc).__name__)
    return ComponentHealth(name=name, ok=True, latency_ms=round((time.perf_counter() - start) * 1000, 1))


async def check_database(engine: AsyncEngine, limit_seconds: float) -> ComponentHealth:
    async def _run() -> None:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))

    return await _probe("database", _run, limit_seconds, (SQLAlchemyError, OSError, TimeoutError))


async def check_redis(client: Redis, limit_seconds: float) -> ComponentHealth:
    async def _run() -> None:
        await client.ping()

    return await _probe("redis", _run, limit_seconds, (RedisError, OSError, TimeoutError))

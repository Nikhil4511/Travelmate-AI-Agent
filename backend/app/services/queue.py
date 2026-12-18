"""Job queue abstraction. The API enqueues; the ARQ worker executes. Tests inject a recording fake."""

from __future__ import annotations

from typing import Any, Protocol

import structlog
from arq import create_pool
from arq.connections import ArqRedis, RedisSettings

from app.core.exceptions import ServiceUnavailable

log = structlog.get_logger("queue")


class JobQueue(Protocol):
    async def enqueue(self, function: str, *args: Any) -> None: ...
    async def aclose(self) -> None: ...


class ArqQueue:
    """Lazy connection: the API starts even if Redis is briefly down; an enqueue then fails with a clear 503."""

    def __init__(self, redis_url: str) -> None:
        self._settings = RedisSettings.from_dsn(redis_url)
        self._pool: ArqRedis | None = None

    async def enqueue(self, function: str, *args: Any) -> None:
        try:
            if self._pool is None:
                self._pool = await create_pool(self._settings)
            job = await self._pool.enqueue_job(function, *args)
        except Exception as exc:
            log.warning("enqueue_failed", function=function, error=type(exc).__name__)
            raise ServiceUnavailable("The planning queue is unavailable. Try again shortly.") from exc
        if job is None:                                  # same job id already queued: nothing to do
            log.info("enqueue_duplicate", function=function)

    async def aclose(self) -> None:
        if self._pool is not None:
            await self._pool.aclose()

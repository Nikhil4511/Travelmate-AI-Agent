"""Integration tests against REAL Redis and PostgreSQL processes started by conftest."""

from __future__ import annotations

import httpx
import pytest
from arq import create_pool
from arq.connections import RedisSettings
from arq.worker import Worker

from app.main import create_app
from app.workers.worker import WorkerSettings, ping_job
from tests.conftest import make_settings

pytestmark = pytest.mark.integration


async def _ready(**overrides: object) -> httpx.Response:
    app = create_app(make_settings(**overrides))
    transport = httpx.ASGITransport(app=app)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            return await c.get("/health/ready")


async def test_ready_when_database_and_redis_are_up(redis_url: str, postgres_url: str) -> None:
    r = await _ready(redis_url=redis_url, database_url=postgres_url)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "ready"
    assert body["components"]["database"]["ok"] is True
    assert body["components"]["redis"]["ok"] is True


async def test_degraded_when_redis_is_down(postgres_url: str) -> None:
    r = await _ready(database_url=postgres_url)  # default redis_url points at a closed port
    assert r.status_code == 503
    body = r.json()
    assert body["status"] == "degraded"
    assert body["components"]["database"]["ok"] is True
    assert body["components"]["redis"]["ok"] is False
    assert body["components"]["redis"]["detail"]  # exception class name only


async def test_degraded_when_database_is_down(redis_url: str) -> None:
    r = await _ready(redis_url=redis_url)  # default database_url points at a closed port
    assert r.status_code == 503
    body = r.json()
    assert body["components"]["redis"]["ok"] is True
    assert body["components"]["database"]["ok"] is False


async def test_unreachable_details_leak_no_credentials(redis_url: str) -> None:
    r = await _ready(redis_url=redis_url, database_url="postgresql+asyncpg://admin:topsecret@127.0.0.1:1/db")
    assert r.status_code == 503
    assert "topsecret" not in r.text


async def test_arq_worker_runs_a_job_through_real_redis(redis_url: str) -> None:
    assert ping_job in WorkerSettings.functions
    redis_settings = RedisSettings.from_dsn(redis_url)
    pool = await create_pool(redis_settings)
    job = await pool.enqueue_job("ping_job")
    assert job is not None
    worker = Worker(
        functions=[ping_job], redis_settings=redis_settings, burst=True, poll_delay=0.1, handle_signals=False
    )
    try:
        await worker.main()
        assert await job.result(timeout=5) == "pong"
    finally:
        await worker.close()
        await pool.aclose()

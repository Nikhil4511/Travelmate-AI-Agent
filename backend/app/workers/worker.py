"""ARQ worker entrypoint. Planning jobs are added in Phase 6.

Run with:  arq app.workers.worker.WorkerSettings
"""

from __future__ import annotations

import os
from typing import Any

from arq.connections import RedisSettings


async def ping_job(_ctx: dict[str, Any]) -> str:
    """Smoke-test job proving the queue, worker and Redis are wired together."""
    return "pong"


class WorkerSettings:
    functions = [ping_job]
    redis_settings = RedisSettings.from_dsn(os.environ.get("REDIS_URL", "redis://localhost:6379/0"))
    max_jobs = 4
    health_check_interval = 30  # lets `arq --check` (container healthcheck) see a fresh heartbeat
    job_timeout = 600
    keep_result = 300

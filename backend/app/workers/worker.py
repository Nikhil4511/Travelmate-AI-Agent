"""ARQ worker: runs planning jobs queued by the API.

Run with:  arq app.workers.worker.WorkerSettings

Jobs take only ids (and the traveller's answer): the API already verified ownership, and the request text is rebuilt
from the trip row. A job never re-raises: the failure is recorded on the run (so the UI can show it) and ARQ does not
retry it, because retrying a half-finished LLM workflow would spend tokens twice. Resume-safety comes from the
PostgreSQL checkpoint, not from job retries.
"""

from __future__ import annotations

import asyncio
import os
import sys
import uuid
from contextlib import AsyncExitStack
from typing import Any

import structlog
from arq.connections import RedisSettings
from redis.asyncio import Redis

from app.agents.langgraph.checkpoint import open_postgres_checkpointer
from app.core.config import Settings, get_settings
from app.core.logging import configure_logging
from app.database.session import create_engine, create_session_factory
from app.llm import LLMGateway
from app.observability import configure_tracing, get_tracing
from app.services.cache import RedisCache
from app.services.external import ExternalApiClient
from app.services.graph_factory import build_graph_deps
from app.services.planning import PlanningRunner
from app.services.registry import build_web_search

if sys.platform == "win32":
    # psycopg (the PostgreSQL checkpointer) cannot run on Windows' default ProactorEventLoop. ARQ imports this module
    # BEFORE it creates its loop, so selecting the selector policy here is enough. Linux/Docker are unaffected.
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

log = structlog.get_logger("worker")
GENERIC_FAILURE = "Planning failed unexpectedly. Please try again."


async def ping_job(_ctx: dict[str, Any]) -> str:
    """Smoke-test job proving the queue, worker and Redis are wired together."""
    return "pong"


async def startup(ctx: dict[str, Any]) -> None:
    settings: Settings = get_settings()
    configure_logging(settings.log_level)
    configure_tracing(settings)
    stack = AsyncExitStack()
    engine = create_engine(settings.database_url)
    redis = Redis.from_url(settings.redis_url, socket_connect_timeout=2, socket_timeout=2)
    ctx.update(settings=settings, stack=stack, session_factory=create_session_factory(engine))
    if settings.llm_enabled:
        search_client = ExternalApiClient("tavily", user_agent=settings.nominatim_user_agent,
                                          timeout_seconds=settings.provider_timeout_seconds, max_retries=1)
        stack.push_async_callback(search_client.aclose)
        web = build_web_search(settings, RedisCache(redis), search_client)
        deps, providers = build_graph_deps(settings, LLMGateway(settings), RedisCache(redis), web)
        ctx["deps_factory"] = lambda: deps
        ctx["saver"] = await stack.enter_async_context(open_postgres_checkpointer(settings.database_url))
        stack.push_async_callback(providers.aclose)
    stack.push_async_callback(redis.aclose)
    stack.push_async_callback(engine.dispose)
    log.info("worker_started", llm_enabled=settings.llm_enabled)


async def shutdown(ctx: dict[str, Any]) -> None:
    await get_tracing().flush()
    stack = ctx.get("stack")      # missing when startup failed (e.g. invalid configuration): nothing to close
    if stack is not None:
        await stack.aclose()


async def _run(ctx: dict[str, Any], run_id: str, action: str, answer: str = "") -> None:
    rid = uuid.UUID(run_id)
    async with ctx["session_factory"]() as session:
        runner = PlanningRunner(session, ctx["settings"], ctx.get("deps_factory"), ctx.get("saver"))
        try:
            if ctx.get("deps_factory") is None:
                raise RuntimeError("LLM_ENABLED is off")
            outcome = await (runner.execute(rid) if action == "start" else runner.execute_resume(rid, answer))
            log.info("run_finished", run_id=run_id, status=outcome.status)
        except Exception as exc:
            log.error("run_crashed", run_id=run_id, error=type(exc).__name__, exc_info=True)
            await session.rollback()
            await runner.mark_failed(rid, GENERIC_FAILURE)


async def run_planning(ctx: dict[str, Any], run_id: str) -> None:
    await _run(ctx, run_id, "start")


async def resume_planning(ctx: dict[str, Any], run_id: str, answer: str) -> None:
    await _run(ctx, run_id, "resume", answer)


class WorkerSettings:
    functions = [ping_job, run_planning, resume_planning]
    on_startup = startup
    on_shutdown = shutdown
    redis_settings = RedisSettings.from_dsn(os.environ.get("REDIS_URL") or Settings().redis_url)
    max_jobs = 4
    max_tries = 1                # never retry a planning job (see module docstring)
    health_check_interval = 30  # lets `arq --check` (container healthcheck) see a fresh heartbeat
    job_timeout = 900
    keep_result = 300

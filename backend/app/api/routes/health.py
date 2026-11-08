"""Liveness and readiness probes."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app import __version__
from app.services.health import check_database, check_redis

router = APIRouter(tags=["health"])


@router.get("/health")
async def liveness(request: Request) -> dict[str, str]:
    """Process is up. Deliberately touches no dependency (used by container healthchecks)."""
    return {"status": "ok", "environment": request.app.state.settings.environment, "version": __version__}


@router.get("/health/ready")
async def readiness(request: Request) -> JSONResponse:
    """All required dependencies reachable; 503 with per-component detail otherwise."""
    state = request.app.state
    limit = state.settings.health_probe_timeout_seconds
    results = await asyncio.gather(check_database(state.engine, limit), check_redis(state.redis, limit))
    components = {
        r.name: {"ok": r.ok, "latency_ms": r.latency_ms, "detail": r.detail} for r in results
    }
    healthy = all(r.ok for r in results)
    return JSONResponse(
        status_code=200 if healthy else 503,
        content={"status": "ready" if healthy else "degraded", "components": components},
    )

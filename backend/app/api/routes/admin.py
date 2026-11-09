"""Admin-only endpoints (role enforced on the backend for every call)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from sqlalchemy import func, select

from app.api.dependencies.auth import require_admin
from app.models import Trip, User

router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(require_admin)])


@router.get("/stats")
async def stats(request: Request) -> dict[str, int]:
    async with request.app.state.session_factory() as db:
        users = (await db.execute(select(func.count()).select_from(User))).scalar_one()
        trips = (await db.execute(select(func.count()).select_from(Trip))).scalar_one()
    return {"users": users, "trips": trips}

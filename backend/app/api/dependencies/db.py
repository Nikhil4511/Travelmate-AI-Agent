"""Per-request database session and the ownership-scoped trip repository."""

from __future__ import annotations

from collections.abc import AsyncIterator

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies.auth import current_auth
from app.repositories.trips import TripRepository
from app.services.auth import AuthContext


async def get_db(request: Request) -> AsyncIterator[AsyncSession]:
    async with request.app.state.session_factory() as session:
        yield session


async def get_trip_repo(
    request: Request,
    ctx: AuthContext = Depends(current_auth),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> TripRepository:
    """Always built from the AUTHENTICATED user's id; there is no way to obtain a repository for someone else."""
    return TripRepository(db, ctx.user.id, max_trips=request.app.state.settings.max_trips_per_user)

"""Trip CRUD. Every route depends on get_trip_repo, which requires authentication and scopes to the caller."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, status

from app.api.dependencies.db import get_trip_repo
from app.repositories.trips import TripRepository
from app.schemas.trip import TripCreate, TripOut, TripPage, TripUpdate

router = APIRouter(prefix="/trips", tags=["trips"])
_repo = Depends(get_trip_repo)


@router.post("", status_code=status.HTTP_201_CREATED, response_model=TripOut)
async def create_trip(body: TripCreate, repo: TripRepository = _repo) -> TripOut:
    return TripOut.model_validate(await repo.create(body))


@router.get("", response_model=TripPage)
async def list_trips(
    limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0, le=100_000), repo: TripRepository = _repo
) -> TripPage:
    trips, total = await repo.list(limit=limit, offset=offset)
    return TripPage(items=[TripOut.model_validate(t) for t in trips], total=total, limit=limit, offset=offset)


@router.get("/{trip_id}", response_model=TripOut)
async def get_trip(trip_id: uuid.UUID, repo: TripRepository = _repo) -> TripOut:
    return TripOut.model_validate(await repo.get(trip_id))


@router.patch("/{trip_id}", response_model=TripOut)
async def update_trip(trip_id: uuid.UUID, body: TripUpdate, repo: TripRepository = _repo) -> TripOut:
    return TripOut.model_validate(await repo.update(trip_id, body))


@router.delete("/{trip_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_trip(trip_id: uuid.UUID, repo: TripRepository = _repo) -> None:
    await repo.delete(trip_id)


@router.post("/{trip_id}/duplicate", status_code=status.HTTP_201_CREATED, response_model=TripOut)
async def duplicate_trip(trip_id: uuid.UUID, repo: TripRepository = _repo) -> TripOut:
    return TripOut.model_validate(await repo.duplicate(trip_id))

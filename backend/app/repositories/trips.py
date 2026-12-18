"""Ownership-enforcing trip access.

The repository is constructed WITH the authenticated user's id and every statement filters on it, so a caller
cannot forget the ownership check. A trip that belongs to someone else is indistinguishable from one that does not
exist (both raise NotFound), so ids cannot be probed.
"""

from __future__ import annotations

import uuid

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppValidationError, NotFound, PermissionDenied
from app.models import Trip
from app.schemas.trip import MAX_TRIP_DAYS, TripCreate, TripUpdate

_NOT_FOUND = "Trip not found."


class TripRepository:
    def __init__(self, db: AsyncSession, user_id: uuid.UUID, *, max_trips: int) -> None:
        self._db = db
        self._user_id = user_id
        self._max_trips = max_trips

    def _owned(self, trip_id: uuid.UUID):  # type: ignore[no-untyped-def]
        return select(Trip).where(Trip.id == trip_id, Trip.user_id == self._user_id)

    async def get(self, trip_id: uuid.UUID) -> Trip:
        trip = (await self._db.execute(self._owned(trip_id))).scalar_one_or_none()
        if trip is None:
            raise NotFound(_NOT_FOUND)
        return trip

    async def list(self, *, limit: int, offset: int) -> tuple[list[Trip], int]:
        base = select(Trip).where(Trip.user_id == self._user_id)
        total = (await self._db.execute(select(func.count()).select_from(base.subquery()))).scalar_one()
        rows = (await self._db.execute(
            base.order_by(Trip.start_date.desc(), Trip.created_at.desc(), Trip.id).limit(limit).offset(offset)
        )).scalars().all()
        return list(rows), total

    async def create(self, data: TripCreate, *, title: str | None = None) -> Trip:
        count = (await self._db.execute(
            select(func.count()).select_from(Trip).where(Trip.user_id == self._user_id))).scalar_one()
        if count >= self._max_trips:
            raise PermissionDenied(f"Trip limit reached ({self._max_trips}). Delete a trip to add another.")
        values = data.model_dump()
        if title:
            values["title"] = title
        trip = Trip(user_id=self._user_id, **values)  # user_id comes from the session, never from the request
        self._db.add(trip)
        await self._db.commit()
        return trip

    async def update(self, trip_id: uuid.UUID, patch: TripUpdate) -> Trip:
        trip = await self.get(trip_id)
        changes = patch.model_dump(exclude_unset=True)
        for required in ("title", "destination_name", "start_date", "end_date", "adults", "children", "currency"):
            if required in changes and changes[required] is None:
                raise AppValidationError(f"{required} cannot be cleared.")
        start = changes.get("start_date", trip.start_date)
        end = changes.get("end_date", trip.end_date)
        if end < start or (end - start).days + 1 > MAX_TRIP_DAYS:  # re-check the merged result, not just the patch
            raise AppValidationError("Trip dates are invalid.")
        for key, value in changes.items():
            setattr(trip, key, value)
        await self._db.commit()
        await self._db.refresh(trip)  # updated_at is set by the database; an async session cannot lazy-load it later
        return trip

    async def delete(self, trip_id: uuid.UUID) -> None:
        result = await self._db.execute(delete(Trip).where(Trip.id == trip_id, Trip.user_id == self._user_id))
        if result.rowcount == 0:  # type: ignore[attr-defined]
            await self._db.rollback()
            raise NotFound(_NOT_FOUND)
        await self._db.commit()

    async def duplicate(self, trip_id: uuid.UUID) -> Trip:
        source = await self.get(trip_id)
        copy = TripCreate.model_validate({
            "title": source.title, "destination_name": source.destination_name, "origin": source.origin,
            "start_date": source.start_date, "end_date": source.end_date, "adults": source.adults,
            "children": source.children, "budget_total": source.budget_total, "currency": source.currency,
            "preferences": source.preferences,
        })
        return await self.create(copy, title=f"Copy of {source.title}"[:200])

"""Schema rules enforced by PostgreSQL itself (not just by application code)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.models import (
    AuthSession,
    Conversation,
    Destination,
    FlightOptionRow,
    HotelOptionRow,
    Itinerary,
    ItineraryActivity,
    ItineraryDay,
    Message,
    Trip,
    User,
    UserFeedback,
)

NOW_PLUS = text("now() + interval '1 hour'")


@pytest.fixture
async def session(db_url: str) -> AsyncIterator[AsyncSession]:
    engine = create_async_engine(db_url)
    async with async_sessionmaker(engine, expire_on_commit=False)() as s:
        yield s
    await engine.dispose()


def make_user(email: str = "a@example.com", **kw) -> User:
    return User(email=email, password_hash="x", **kw)


def make_trip(user: User, **kw) -> Trip:
    defaults = dict(user_id=user.id, title="t", destination_name="Lisbon",
                    start_date=date(2027, 3, 1), end_date=date(2027, 3, 5))
    return Trip(**{**defaults, **kw})


async def count(session: AsyncSession, model) -> int:
    return (await session.execute(select(func.count()).select_from(model))).scalar_one()


async def test_email_is_unique_case_insensitively(session):
    session.add(make_user("Person@Example.com"))
    await session.commit()
    session.add(make_user("person@EXAMPLE.com"))
    with pytest.raises(IntegrityError):
        await session.commit()


async def test_role_must_be_user_or_admin(session):
    session.add(make_user(role="superuser"))
    with pytest.raises(IntegrityError):
        await session.commit()


@pytest.mark.parametrize("override", [
    {"end_date": date(2027, 2, 1)},     # return before departure
    {"adults": 0},                      # at least one adult
    {"children": -1},
    {"budget_total": Decimal("-1")},
    {"status": "bogus"},
])
async def test_trip_check_constraints(session, override):
    user = make_user()
    session.add(user)
    await session.flush()
    session.add(make_trip(user, **override))
    with pytest.raises(IntegrityError):
        await session.commit()


async def test_deleting_a_user_cascades_through_everything_they_own(session):
    user = make_user()
    session.add(user)
    await session.flush()
    trip = make_trip(user)
    session.add(trip)
    await session.flush()
    itin = Itinerary(trip_id=trip.id, version=1, is_current=True)
    session.add(itin)
    await session.flush()
    day = ItineraryDay(itinerary_id=itin.id, day_number=1)
    session.add(day)
    await session.flush()
    conv = Conversation(user_id=user.id, trip_id=trip.id)
    session.add(conv)
    await session.flush()
    session.add_all([
        ItineraryActivity(day_id=day.id, position=0, title="Tram 28"),
        Message(conversation_id=conv.id, role="user", content="hi"),
        AuthSession(user_id=user.id, token_hash="h" * 64, idle_expires_at=func.now(), absolute_expires_at=func.now()),
        UserFeedback(user_id=user.id, trip_id=trip.id, rating=5),
    ])
    await session.commit()

    await session.execute(text("DELETE FROM users"))
    await session.commit()
    for model in (Trip, Itinerary, ItineraryDay, ItineraryActivity, Conversation, Message, AuthSession, UserFeedback):
        assert await count(session, model) == 0, model.__name__


async def test_deleting_a_trip_removes_children_but_keeps_user_and_feedback(session):
    user = make_user()
    session.add(user)
    await session.flush()
    trip = make_trip(user)
    session.add(trip)
    await session.flush()
    session.add_all([
        Itinerary(trip_id=trip.id, version=1),
        UserFeedback(user_id=user.id, trip_id=trip.id, rating=4),
    ])
    await session.commit()
    await session.execute(text("DELETE FROM trips"))
    await session.commit()
    assert await count(session, Itinerary) == 0
    assert await count(session, User) == 1
    feedback = (await session.execute(select(UserFeedback))).scalar_one()
    assert feedback.trip_id is None  # feedback survives, detached from the deleted trip


async def test_deleting_shared_destination_keeps_trips(session):
    user = make_user()
    dest = Destination(name="Lisbon", osm_ref="relation/1")
    session.add_all([user, dest])
    await session.flush()
    session.add(make_trip(user, destination_id=dest.id))
    await session.commit()
    await session.execute(text("DELETE FROM destinations"))
    await session.commit()
    trip = (await session.execute(select(Trip))).scalar_one()
    assert trip.destination_id is None and trip.destination_name == "Lisbon"


async def test_only_one_current_itinerary_per_trip_and_unique_versions(session):
    user = make_user()
    session.add(user)
    await session.flush()
    trip = make_trip(user)
    session.add(trip)
    await session.flush()
    trip_id = trip.id  # rollback expires ORM objects; async sessions cannot lazy-load them afterwards
    session.add_all([Itinerary(trip_id=trip_id, version=1, is_current=False),
                     Itinerary(trip_id=trip_id, version=2, is_current=True)])
    await session.commit()
    session.add(Itinerary(trip_id=trip_id, version=3, is_current=True))
    with pytest.raises(IntegrityError):
        await session.commit()
    await session.rollback()
    session.add(Itinerary(trip_id=trip_id, version=2, is_current=False))
    with pytest.raises(IntegrityError):
        await session.commit()


async def test_provider_rows_must_declare_valid_provenance_and_sane_values(session):
    user = make_user()
    session.add(user)
    await session.flush()
    trip = make_trip(user)
    session.add(trip)
    await session.flush()
    stamp = func.now()
    trip_id = trip.id
    bad_rows = [
        FlightOptionRow(trip_id=trip_id, provider="p", provenance="real", price=Decimal("1"),
                        currency="USD", fetched_at=stamp),
        FlightOptionRow(trip_id=trip_id, provider="p", provenance="demo", price=Decimal("-1"),
                        currency="USD", fetched_at=stamp),
        HotelOptionRow(trip_id=trip_id, provider="p", provenance="demo", name="h", price_per_night=Decimal("1"),
                       currency="USD", rating=11, fetched_at=stamp),
    ]
    for row in bad_rows:
        session.add(row)
        with pytest.raises(IntegrityError):
            await session.commit()
        await session.rollback()


async def test_money_is_exact_decimal_not_float(session):
    user = make_user()
    session.add(user)
    await session.flush()
    session.add(make_trip(user, budget_total=Decimal("1234.56")))
    await session.commit()
    trip = (await session.execute(select(Trip))).scalar_one()
    assert trip.budget_total == Decimal("1234.56") and isinstance(trip.budget_total, Decimal)


async def test_foreign_key_to_missing_parent_is_rejected(session):
    import uuid
    session.add(Trip(user_id=uuid.uuid4(), title="t", destination_name="x",
                     start_date=date(2027, 1, 1), end_date=date(2027, 1, 2)))
    with pytest.raises(IntegrityError):
        await session.commit()


async def test_updated_at_changes_on_update(session):
    user = make_user()
    session.add(user)
    await session.commit()
    first = user.updated_at
    user.display_name = "New"
    await session.commit()
    await session.refresh(user)
    assert user.updated_at > first

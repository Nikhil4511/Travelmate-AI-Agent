"""Trip planning tables. Money is NUMERIC(12,2) with an explicit currency, never float."""

from __future__ import annotations

import uuid
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    Time,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, TimestampMixin

MONEY = Numeric(12, 2)
PROVENANCE_CHECK = "provenance IN ('live','cached_live','estimated','demo')"
TRIP_STATUSES = ("draft", "planning", "planned", "failed", "archived")


class Destination(IdMixin, Base):
    """Shared reference data (not user-owned)."""

    __tablename__ = "destinations"
    __table_args__ = (CheckConstraint("lat BETWEEN -90 AND 90 AND lon BETWEEN -180 AND 180", name="coords"),)

    name: Mapped[str] = mapped_column(String(200), nullable=False)
    country_code: Mapped[str | None] = mapped_column(String(2))
    lat: Mapped[float | None] = mapped_column(Float)
    lon: Mapped[float | None] = mapped_column(Float)
    osm_ref: Mapped[str | None] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class Trip(IdMixin, TimestampMixin, Base):
    __tablename__ = "trips"
    __table_args__ = (
        CheckConstraint("end_date >= start_date", name="dates"),
        CheckConstraint("adults >= 1 AND children >= 0", name="travellers"),
        CheckConstraint("budget_total IS NULL OR budget_total >= 0", name="budget"),
        CheckConstraint("status IN ('draft','planning','planned','failed','archived')", name="status"),
        Index("ix_trips_user_id_start_date", "user_id", "start_date"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    # Destination text always exists; the shared row is linked once geocoded. Deleting a destination keeps trips.
    destination_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("destinations.id", ondelete="SET NULL"))
    destination_name: Mapped[str] = mapped_column(String(200), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    origin: Mapped[str | None] = mapped_column(String(200))
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    adults: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    children: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    budget_total: Mapped[Decimal | None] = mapped_column(MONEY)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="INR", server_default="USD")
    preferences: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict, server_default="{}")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="draft", server_default="draft")


class PlanningRun(IdMixin, Base):
    __tablename__ = "planning_runs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('queued','running','awaiting_input','completed','failed','cancelled')", name="status"
        ),
        Index("ix_planning_runs_trip_id", "trip_id"),
    )

    trip_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("trips.id", ondelete="CASCADE"), nullable=False)
    thread_id: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="queued", server_default="queued")
    revision_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    total_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    est_cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))
    # Outcome summary so the API can answer without loading the graph (the checkpoint stays the source of truth).
    plan: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    plan_status: Mapped[str | None] = mapped_column(String(16))
    questions: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list, server_default="[]")
    warnings: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list, server_default="[]")
    reason: Mapped[str | None] = mapped_column(String(300))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Itinerary(IdMixin, Base):
    __tablename__ = "itineraries"
    __table_args__ = (
        UniqueConstraint("trip_id", "version", name="uq_itineraries_trip_id_version"),
        # At most one current itinerary per trip.
        Index("uq_itineraries_current", "trip_id", unique=True, postgresql_where=text("is_current")),
    )

    trip_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("trips.id", ondelete="CASCADE"), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    is_current: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    validation_report: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class ItineraryDay(IdMixin, Base):
    __tablename__ = "itinerary_days"
    __table_args__ = (
        UniqueConstraint("itinerary_id", "day_number", name="uq_itinerary_days_itinerary_id_day_number"),
        CheckConstraint("day_number >= 1", name="day_number"),
        CheckConstraint("est_cost IS NULL OR est_cost >= 0", name="est_cost"),
    )

    itinerary_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("itineraries.id", ondelete="CASCADE"), nullable=False
    )
    day_number: Mapped[int] = mapped_column(Integer, nullable=False)
    day_date: Mapped[date | None] = mapped_column(Date)
    est_cost: Mapped[Decimal | None] = mapped_column(MONEY)


class ItineraryActivity(IdMixin, Base):
    __tablename__ = "itinerary_activities"
    __table_args__ = (
        UniqueConstraint("day_id", "position", name="uq_itinerary_activities_day_id_position"),
        CheckConstraint("position >= 0", name="position"),
        CheckConstraint("duration_min IS NULL OR duration_min > 0", name="duration"),
        CheckConstraint("est_cost IS NULL OR est_cost >= 0", name="est_cost"),
    )

    day_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("itinerary_days.id", ondelete="CASCADE"), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    category: Mapped[str | None] = mapped_column(String(40))
    description: Mapped[str | None] = mapped_column(Text)
    start_time: Mapped[time | None] = mapped_column(Time)
    duration_min: Mapped[int | None] = mapped_column(Integer)
    lat: Mapped[float | None] = mapped_column(Float)
    lon: Mapped[float | None] = mapped_column(Float)
    est_cost: Mapped[Decimal | None] = mapped_column(MONEY)
    alternatives: Mapped[list[Any]] = mapped_column(JSONB, nullable=False, default=list, server_default="[]")


class FlightOptionRow(IdMixin, Base):
    __tablename__ = "flight_options"
    __table_args__ = (
        CheckConstraint(PROVENANCE_CHECK, name="provenance"),
        CheckConstraint("price >= 0", name="price"),
        Index("ix_flight_options_trip_id", "trip_id"),
    )

    trip_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("trips.id", ondelete="CASCADE"), nullable=False)
    provider: Mapped[str] = mapped_column(String(40), nullable=False)
    provenance: Mapped[str] = mapped_column(String(16), nullable=False)
    price: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    segments: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict, server_default="{}")
    booking_url: Mapped[str | None] = mapped_column(String(2048))  # NULL unless a provider returned a real link
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class HotelOptionRow(IdMixin, Base):
    __tablename__ = "hotel_options"
    __table_args__ = (
        CheckConstraint(PROVENANCE_CHECK, name="provenance"),
        CheckConstraint("price_per_night >= 0", name="price"),
        CheckConstraint("rating IS NULL OR rating BETWEEN 0 AND 10", name="rating"),
        Index("ix_hotel_options_trip_id", "trip_id"),
    )

    trip_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("trips.id", ondelete="CASCADE"), nullable=False)
    provider: Mapped[str] = mapped_column(String(40), nullable=False)
    provenance: Mapped[str] = mapped_column(String(16), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    price_per_night: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    rating: Mapped[float | None] = mapped_column(Float)  # NULL = unknown; never invented
    amenities: Mapped[list[Any]] = mapped_column(JSONB, nullable=False, default=list, server_default="[]")
    booking_url: Mapped[str | None] = mapped_column(String(2048))
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class Restaurant(IdMixin, Base):
    __tablename__ = "restaurants"
    __table_args__ = (Index("ix_restaurants_trip_id", "trip_id"),)

    trip_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("trips.id", ondelete="CASCADE"), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    lat: Mapped[float | None] = mapped_column(Float)
    lon: Mapped[float | None] = mapped_column(Float)
    osm_ref: Mapped[str | None] = mapped_column(String(64))
    tags: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict, server_default="{}")


class SavedPlace(IdMixin, Base):
    __tablename__ = "saved_places"
    __table_args__ = (
        Index(
            "uq_saved_places_user_osm", "user_id", "osm_ref", unique=True, postgresql_where=text("osm_ref IS NOT NULL")
        ),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    lat: Mapped[float | None] = mapped_column(Float)
    lon: Mapped[float | None] = mapped_column(Float)
    osm_ref: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class TravelExpense(IdMixin, Base):
    __tablename__ = "travel_expenses"
    __table_args__ = (
        CheckConstraint("amount >= 0", name="amount"),
        Index("ix_travel_expenses_trip_id", "trip_id"),
    )

    trip_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("trips.id", ondelete="CASCADE"), nullable=False)
    category: Mapped[str] = mapped_column(String(40), nullable=False)
    amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    amount_in_trip_currency: Mapped[Decimal | None] = mapped_column(MONEY)
    basis: Mapped[str | None] = mapped_column(String(200))  # how the number was derived (rate date, source)

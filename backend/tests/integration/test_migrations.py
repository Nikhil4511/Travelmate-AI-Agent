"""Migrations against a REAL PostgreSQL: up, no drift from models, down, up again."""

from __future__ import annotations

import asyncio

from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.models import Base
from tests import db_utils

EXPECTED_TABLES = {
    "users", "user_preferences", "auth_sessions", "password_reset_tokens", "destinations", "trips",
    "planning_runs", "itineraries", "itinerary_days", "itinerary_activities", "flight_options",
    "hotel_options", "restaurants", "saved_places", "travel_expenses", "conversations", "messages",
    "agent_execution_logs", "user_feedback", "travel_experiences", "payments",
}


async def _tables(url: str) -> set[str]:
    engine = create_async_engine(url)
    async with engine.connect() as conn:
        rows = await conn.execute(text("SELECT tablename FROM pg_tables WHERE schemaname='public'"))
        names = set(rows.scalars().all())
    await engine.dispose()
    return names - {"alembic_version"}


async def test_upgrade_creates_every_required_table(migrated_db_url):
    assert await _tables(migrated_db_url) == EXPECTED_TABLES


async def test_models_and_migrations_have_not_drifted(migrated_db_url):
    """If a model changes without a migration, autogenerate would find a diff and this fails."""
    engine = create_async_engine(migrated_db_url)

    def diff(sync_conn):
        ctx = MigrationContext.configure(sync_conn, opts={"compare_type": True})
        return compare_metadata(ctx, Base.metadata)

    async with engine.connect() as conn:
        differences = await conn.run_sync(diff)
    await engine.dispose()
    assert differences == [], f"models differ from migrations: {differences}"


async def test_downgrade_to_base_then_upgrade_again(postgres_url):
    url = await asyncio.to_thread(db_utils.create_database, postgres_url, "mig")
    await asyncio.to_thread(db_utils.upgrade, url)
    assert await _tables(url) == EXPECTED_TABLES
    await asyncio.to_thread(db_utils.downgrade, url, "base")
    assert await _tables(url) == set()
    await asyncio.to_thread(db_utils.upgrade, url)
    assert await _tables(url) == EXPECTED_TABLES


async def test_migration_refuses_to_run_without_a_database_url(monkeypatch):
    import pytest
    from alembic import command

    monkeypatch.delenv("DATABASE_URL", raising=False)
    cfg = db_utils.alembic_config("")
    cfg.attributes.pop("url")
    with pytest.raises(RuntimeError, match="No database URL"):
        await asyncio.to_thread(command.upgrade, cfg, "head")

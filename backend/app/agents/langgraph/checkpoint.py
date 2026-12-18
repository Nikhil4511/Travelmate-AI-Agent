"""Durable checkpoints in PostgreSQL (LangGraph's own saver and tables).

LangGraph creates and versions its checkpoint tables itself (`saver.setup()`, idempotent); they are intentionally NOT in
the Alembic migrations. Windows note: psycopg's async mode needs the selector event loop, so on Windows outside Docker
set `asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())` before starting the app. Inside the
Linux containers this does not apply.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver


def libpq_url(sqlalchemy_url: str) -> str:
    """postgresql+asyncpg://... (SQLAlchemy) -> postgresql://... (psycopg / libpq)."""
    for prefix in ("postgresql+asyncpg://", "postgresql+psycopg://"):
        if sqlalchemy_url.startswith(prefix):
            return "postgresql://" + sqlalchemy_url[len(prefix):]
    return sqlalchemy_url


@asynccontextmanager
async def open_postgres_checkpointer(database_url: str) -> AsyncIterator[BaseCheckpointSaver[Any]]:
    async with AsyncPostgresSaver.from_conn_string(libpq_url(database_url)) as saver:
        await saver.setup()
        yield saver

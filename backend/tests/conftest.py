"""Shared fixtures.

`redis_url` / `postgres_url` start REAL throw-away server processes on free local ports
(no mocks), and skip with a clear reason if the binaries are not installed.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from typing import Any

import pytest
import structlog

from app.core.config import Settings
from tests.servers import Unavailable, postgres_server, redis_server


def make_settings(**overrides: Any) -> Settings:
    """Valid test settings, isolated from the real environment and any .env file."""
    values: dict[str, Any] = {
        "environment": "test",
        "secret_key": "s" * 40,
        "jwt_secret_key": "j" * 40,
        "llm_enabled": False,
        "argon2_time_cost": 1,
        "argon2_memory_cost_kib": 8,
        "argon2_parallelism": 1,
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


@pytest.fixture(autouse=True)
def _reset_logging():
    """configure_logging() binds structlog to whatever sys.stdout is at that moment; pytest later closes that capture
    stream, so a later test that logs would crash. Start and end every test from structlog's defaults."""
    structlog.reset_defaults()
    structlog.contextvars.clear_contextvars()
    yield
    structlog.reset_defaults()
    structlog.contextvars.clear_contextvars()


@pytest.fixture(autouse=True)
def _isolate_env(monkeypatch: pytest.MonkeyPatch) -> None:
    names = {name.upper() for name in Settings.model_fields}
    for key in list(os.environ):
        if key.upper() in names:
            monkeypatch.delenv(key, raising=False)


@pytest.fixture(scope="session")
def redis_url() -> Iterator[str]:
    try:
        with redis_server() as url:
            yield url
    except Unavailable as exc:
        pytest.skip(f"BLOCKED: {exc}")


@pytest.fixture(scope="session")
def postgres_url() -> Iterator[str]:
    try:
        with postgres_server() as url:
            yield url
    except Unavailable as exc:
        pytest.skip(f"BLOCKED: {exc}")


@pytest.fixture(scope="session")
def migrated_db_url(postgres_url: str) -> str:
    """A real database with ALL migrations applied (the schema the app really runs on)."""
    from tests import db_utils

    url = db_utils.create_database(postgres_url)
    db_utils.upgrade(url)
    return url


@pytest.fixture
async def db_url(migrated_db_url: str) -> str:
    """Migrated database, emptied before each test."""
    from tests import db_utils

    await db_utils.truncate_all(migrated_db_url)
    return migrated_db_url


@pytest.fixture
async def api(db_url: str, redis_url: str):
    from tests.api_helpers import make_api

    async with make_api(db_url, redis_url) as instance:
        yield instance

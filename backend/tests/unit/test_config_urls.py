"""Hosting URLs: plain postgres:// is upgraded to the asyncpg driver; a URL with no host is reported by name."""

from __future__ import annotations

from tests.conftest import make_settings

GOOD = {"secret_key": "a" * 40, "jwt_secret_key": "b" * 40}


def test_plain_postgres_urls_get_the_asyncpg_driver():
    for plain in ("postgresql://u:p@db.internal:5432/app", "postgres://u:p@db.internal:5432/app"):
        assert make_settings(database_url=plain).database_url == "postgresql+asyncpg://u:p@db.internal:5432/app"
    asyncpg = "postgresql+asyncpg://u:p@db.internal:5432/app"
    assert make_settings(database_url=asyncpg).database_url == asyncpg


def test_urls_without_a_host_are_named_in_the_error():
    s = make_settings(environment="production", database_url="postgresql+asyncpg://:@:5432/",
                      redis_url="redis://default:@:6379", **GOOD)
    text = " ".join(s.problems())
    assert "DATABASE_URL has no host name" in text and "REDIS_URL has no host name" in text


def test_a_real_host_is_accepted():
    s = make_settings(environment="production", database_url="postgresql://u:p@postgres.railway.internal:5432/rw",
                      redis_url="redis://default:p@redis.railway.internal:6379", **GOOD)
    assert not [p for p in s.problems() if "host name" in p]

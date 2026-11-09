"""Run the REAL app (real lifespan, PostgreSQL, Redis) behind an in-process HTTP client."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.main import create_app
from tests.conftest import make_settings

STRONG = "correct horse battery staple"


@dataclass
class Api:
    client: httpx.AsyncClient
    app: Any
    outbox: list[tuple[str, str]] = field(default_factory=list)  # (email, reset token) "sent" by the fake mailer

    async def register(self, email: str = "alice@example.com", password: str = STRONG, **extra: Any) -> httpx.Response:
        return await self.client.post("/auth/register", json={"email": email, "password": password, **extra})

    async def login(self, email: str = "alice@example.com", password: str = STRONG, **kw: Any) -> httpx.Response:
        return await self.client.post("/auth/login", json={"email": email, "password": password}, **kw)

    async def signed_in(self, email: str = "alice@example.com", password: str = STRONG) -> dict[str, str]:
        """Register + login; returns Authorization headers."""
        reg = await self.register(email, password)
        assert reg.status_code == 201, reg.text
        res = await self.login(email, password)
        assert res.status_code == 200, res.text
        return {"Authorization": f"Bearer {res.json()['session_token']}"}

    def db(self) -> AsyncSession:
        session: AsyncSession = self.app.state.session_factory()
        return session

    async def sql(self, statement: str, **params: Any) -> Any:
        async with self.db() as s:
            result = await s.execute(text(statement), params)
            await s.commit()
            return result.fetchall() if result.returns_rows else None


@asynccontextmanager
async def make_api(
    db_url: str, redis_url: str, *, client_addr: str = "203.0.113.7", flush: bool = True, **settings: Any
) -> AsyncIterator[Api]:
    values = {"auth_rate_limit_per_minute": 1000, **settings}  # generous unless a test is about rate limiting
    app = create_app(make_settings(database_url=db_url, redis_url=redis_url, **values))
    async with app.router.lifespan_context(app):
        if flush:  # skipped when the test deliberately points at a dead Redis
            await app.state.redis.flushdb()
        outbox: list[tuple[str, str]] = []

        class CapturingMailer:
            async def send_password_reset(self, to_email: str, token: str) -> None:
                outbox.append((to_email, token))

        app.state.auth_service._email = CapturingMailer()
        transport = httpx.ASGITransport(app=app, client=(client_addr, 5000))
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            yield Api(client=client, app=app, outbox=outbox)

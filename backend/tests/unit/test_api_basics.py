"""Error mapping, request-id and security headers. No external services needed."""

from __future__ import annotations

from collections.abc import AsyncIterator

import httpx
import pytest
from pydantic import BaseModel

from app.core.exceptions import NotFound, ProviderTimeout, RateLimited
from app.main import create_app
from tests.conftest import make_settings


class Body(BaseModel):
    count: int


@pytest.fixture
async def client() -> AsyncIterator[httpx.AsyncClient]:
    app = create_app(make_settings())

    @app.get("/_t/notfound")
    async def _nf() -> None:
        raise NotFound("Trip not found.")

    @app.get("/_t/provider")
    async def _prov() -> None:
        raise ProviderTimeout(details={"provider": "weather"})

    @app.get("/_t/ratelimit")
    async def _rl() -> None:
        raise RateLimited()

    @app.get("/_t/boom")
    async def _boom() -> None:
        raise RuntimeError("db password is hunter2")

    @app.post("/_t/body")
    async def _body(body: Body) -> dict[str, int]:
        return {"count": body.count}

    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


async def test_liveness_needs_no_dependencies(client: httpx.AsyncClient) -> None:
    r = await client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok" and body["environment"] == "test" and body["version"]


async def test_app_error_mapped_with_stable_body(client: httpx.AsyncClient) -> None:
    r = await client.get("/_t/notfound")
    assert r.status_code == 404
    body = r.json()
    assert body["error_code"] == "not_found"
    assert body["message"] == "Trip not found."
    assert body["request_id"] == r.headers["x-request-id"]


async def test_error_subclass_status_and_details(client: httpx.AsyncClient) -> None:
    r = await client.get("/_t/provider")
    assert r.status_code == 504
    assert r.json()["error_code"] == "provider_timeout"
    assert r.json()["details"] == {"provider": "weather"}
    assert (await client.get("/_t/ratelimit")).status_code == 429


async def test_unhandled_exception_hides_internals(client: httpx.AsyncClient) -> None:
    r = await client.get("/_t/boom")
    assert r.status_code == 500
    assert r.json()["error_code"] == "internal_error"
    assert "hunter2" not in r.text and "RuntimeError" not in r.text


async def test_validation_error_does_not_echo_input(client: httpx.AsyncClient) -> None:
    r = await client.post("/_t/body", json={"count": "<script>alert(1)</script>"})
    assert r.status_code == 422
    body = r.json()
    assert body["error_code"] == "validation_error"
    assert "<script>" not in r.text
    assert body["issues"][0]["loc"] == ["body", "count"]


async def test_unknown_route_uses_error_envelope(client: httpx.AsyncClient) -> None:
    r = await client.get("/nope")
    assert r.status_code == 404
    assert r.json()["error_code"] == "not_found"


async def test_well_formed_request_id_is_echoed_and_bad_one_replaced(client: httpx.AsyncClient) -> None:
    good = await client.get("/health", headers={"X-Request-ID": "abc-12345678"})
    assert good.headers["x-request-id"] == "abc-12345678"
    bad = await client.get("/health", headers={"X-Request-ID": "x\r\ninjected: 1 <b>"})
    assert bad.headers["x-request-id"] != "x\r\ninjected: 1 <b>"
    assert len(bad.headers["x-request-id"]) == 36


async def test_security_headers_present(client: httpx.AsyncClient) -> None:
    h = (await client.get("/health")).headers
    assert h["x-content-type-options"] == "nosniff"
    assert h["x-frame-options"] == "DENY"
    assert h["referrer-policy"] == "no-referrer"
    assert "default-src 'none'" in h["content-security-policy"]
    assert "strict-transport-security" not in h  # only in production


async def test_hsts_only_in_production() -> None:
    app = create_app(
        make_settings(
            environment="production",
            secret_key="a" * 40,
            jwt_secret_key="b" * 40,
            api_base_url="https://api.example.com",
            cors_allowed_origins=["https://app.example.com"],
        )
    )
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        r = await c.get("/health")
        assert "max-age" in r.headers["strict-transport-security"]
        assert (await c.get("/docs")).status_code == 404  # docs disabled in production


async def test_cors_allows_only_configured_origin(client: httpx.AsyncClient) -> None:
    ok = await client.get("/health", headers={"Origin": "http://localhost:8501"})
    assert ok.headers.get("access-control-allow-origin") == "http://localhost:8501"
    evil = await client.get("/health", headers={"Origin": "http://evil.example.com"})
    assert "access-control-allow-origin" not in evil.headers

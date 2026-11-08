import httpx
import pytest

from services.api_client import ApiClient, ApiUnavailable
from services.config import get_frontend_settings

READY = {
    "status": "ready",
    "components": {"database": {"ok": True, "latency_ms": 1.2}, "redis": {"ok": True, "latency_ms": 0.5}},
}
DEGRADED = {
    "status": "degraded",
    "components": {
        "database": {"ok": True, "latency_ms": 1.0},
        "redis": {"ok": False, "latency_ms": 2.0, "detail": "ConnectionError"},
    },
}


def client_for(handler: httpx.MockTransport) -> ApiClient:
    return ApiClient("http://api.test", timeout=1.0, transport=handler)


def test_ready_parses_200() -> None:
    c = client_for(httpx.MockTransport(lambda r: httpx.Response(200, json=READY)))
    assert c.ready().status == "ready"


def test_degraded_503_body_is_still_parsed() -> None:
    c = client_for(httpx.MockTransport(lambda r: httpx.Response(503, json=DEGRADED)))
    result = c.ready()
    assert result.status == "degraded"
    assert result.components["redis"].ok is False


@pytest.mark.parametrize("status", [401, 404, 500, 502])
def test_unexpected_status_raises(status: int) -> None:
    c = client_for(httpx.MockTransport(lambda r: httpx.Response(status, json={})))
    with pytest.raises(ApiUnavailable):
        c.ready()


def test_invalid_json_raises() -> None:
    c = client_for(httpx.MockTransport(lambda r: httpx.Response(200, content=b"<html>nope</html>")))
    with pytest.raises(ApiUnavailable):
        c.ready()


def test_schema_mismatch_raises() -> None:
    c = client_for(httpx.MockTransport(lambda r: httpx.Response(200, json={"status": "weird"})))
    with pytest.raises(ApiUnavailable):
        c.ready()


def test_network_error_raises_without_leaking_details() -> None:
    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused to secret-host")

    with pytest.raises(ApiUnavailable) as exc:
        client_for(httpx.MockTransport(boom)).ready()
    assert "secret-host" not in str(exc.value)


def test_settings_validation(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("API_BASE_URL", "http://api:8000/")
    assert get_frontend_settings().api_base_url == "http://api:8000"
    monkeypatch.setenv("API_BASE_URL", "ftp://nope")
    with pytest.raises(ValueError):
        get_frontend_settings()

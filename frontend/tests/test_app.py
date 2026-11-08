"""Render the real Streamlit script with AppTest (no browser)."""

from pathlib import Path

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from services.api_client import ApiClient, ApiUnavailable, ComponentStatus, ReadyStatus

APP = str(Path(__file__).resolve().parent.parent / "app.py")


@pytest.fixture(autouse=True)
def _fresh_cache() -> None:
    st.cache_data.clear()


def markdown_text(at: AppTest) -> str:
    return "\n".join(str(m.value) for m in at.markdown)


def run_app() -> AppTest:
    at = AppTest.from_file(APP, default_timeout=20)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    return at


def test_ready_state_renders(monkeypatch: pytest.MonkeyPatch) -> None:
    ok = ComponentStatus(ok=True, latency_ms=1.5)
    ready = ReadyStatus(status="ready", components={"database": ok, "redis": ok})
    monkeypatch.setattr(ApiClient, "ready", lambda self: ready)
    text = markdown_text(run_app())
    assert "TravelMate AI" in text
    assert "Your Next Journey, Planned by AI." in text
    assert "All systems operational" in text
    assert "database" in text and "redis" in text
    assert "--tm-primary" in text  # design tokens were injected


def test_degraded_state_renders(monkeypatch: pytest.MonkeyPatch) -> None:
    comps = {
        "database": ComponentStatus(ok=True, latency_ms=1),
        "redis": ComponentStatus(ok=False, latency_ms=2, detail="ConnectionError"),
    }
    degraded = ReadyStatus(status="degraded", components=comps)
    monkeypatch.setattr(ApiClient, "ready", lambda self: degraded)
    text = markdown_text(run_app())
    assert "Service degraded" in text
    assert "Offline" in text
    assert "ConnectionError" not in text  # internal detail is not shown to end users


def test_offline_state_is_friendly_and_has_no_traceback(monkeypatch: pytest.MonkeyPatch) -> None:
    def down(self: ApiClient) -> ReadyStatus:
        raise ApiUnavailable("Cannot reach the API (ConnectError).")

    monkeypatch.setattr(ApiClient, "ready", down)
    at = run_app()
    text = markdown_text(at)
    assert "Backend unavailable" in text
    assert "Traceback" not in text


def test_real_unreachable_backend_degrades_gracefully(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("API_BASE_URL", "http://127.0.0.1:1")
    monkeypatch.setenv("API_REQUEST_TIMEOUT_SECONDS", "1")
    assert "Backend unavailable" in markdown_text(run_app())

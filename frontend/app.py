"""TravelMate AI: Streamlit entry point (Phase 2 shell).

The page checks the backend's readiness endpoint and renders the result. Navigation,
authentication and the real pages arrive in later phases.
"""

from __future__ import annotations

from typing import Any

import streamlit as st

from components.layout import StatusRow, inject_styles, render_header, render_status_panel
from services.api_client import ApiClient, ApiUnavailable
from services.config import get_frontend_settings

st.set_page_config(page_title="TravelMate AI", page_icon="✈️", layout="wide", initial_sidebar_state="collapsed")


@st.cache_data(ttl=5, show_spinner=False)
def fetch_backend_status(base_url: str, timeout: float) -> dict[str, Any]:
    """Cached for a few seconds. Contains no user data, so sharing across sessions is safe."""
    client = ApiClient(base_url, timeout)
    try:
        ready = client.ready()
    except ApiUnavailable as exc:
        return {"state": "offline", "error": str(exc), "components": {}}
    finally:
        client.close()
    return {
        "state": ready.status,
        "error": None,
        "components": {name: c.model_dump() for name, c in ready.components.items()},
    }


def main() -> None:
    inject_styles()
    settings = get_frontend_settings()
    status = fetch_backend_status(settings.api_base_url, settings.request_timeout_seconds)

    badge = {
        "ready": ("ok", "All systems operational"),
        "degraded": ("warn", "Service degraded"),
        "offline": ("down", "Backend unavailable"),
    }[status["state"]]
    render_header(*badge)

    if status["state"] == "offline":
        render_status_panel(
            "Backend unavailable",
            "We could not reach the TravelMate API. Please try again in a moment.",
            [],
        )
        return

    rows = [
        StatusRow(
            name=name,
            meta=f"{comp['latency_ms']} ms",
            kind="ok" if comp["ok"] else "down",
            label="Online" if comp["ok"] else "Offline",
        )
        for name, comp in status["components"].items()
    ]
    message = (
        "Backend and data services are healthy."
        if status["state"] == "ready"
        else "Some services are unavailable. Planning features may be limited."
    )
    render_status_panel("System status", message, rows)


main()

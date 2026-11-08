"""HTTP client for the FastAPI backend.

The Streamlit *server* calls the API (backend-for-frontend pattern), so tokens and
credentials never reach the browser. Authentication headers are added in Phase 3.
"""

from __future__ import annotations

from typing import Literal

import httpx
from pydantic import BaseModel, ValidationError


class ApiUnavailable(Exception):
    """The backend could not be reached or returned an unusable response."""


class ComponentStatus(BaseModel):
    ok: bool
    latency_ms: float
    detail: str | None = None


class ReadyStatus(BaseModel):
    status: Literal["ready", "degraded"]
    components: dict[str, ComponentStatus]


class ApiClient:
    def __init__(
        self,
        base_url: str,
        timeout: float = 5.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._client = httpx.Client(base_url=base_url, timeout=timeout, transport=transport)

    def ready(self) -> ReadyStatus:
        """Fetch /health/ready. A 503 still carries a valid body describing what is down."""
        try:
            response = self._client.get("/health/ready")
        except httpx.HTTPError as exc:
            raise ApiUnavailable(f"Cannot reach the API ({type(exc).__name__}).") from exc
        if response.status_code not in (200, 503):
            raise ApiUnavailable(f"The API returned an unexpected status ({response.status_code}).")
        try:
            return ReadyStatus.model_validate(response.json())
        except (ValueError, ValidationError) as exc:
            raise ApiUnavailable("The API returned an unreadable response.") from exc

    def close(self) -> None:
        self._client.close()

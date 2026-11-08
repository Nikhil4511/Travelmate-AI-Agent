"""Frontend runtime configuration (server-side only; never sent to the browser)."""

from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class FrontendSettings:
    api_base_url: str
    request_timeout_seconds: float


def get_frontend_settings() -> FrontendSettings:
    base_url = os.environ.get("API_BASE_URL", "http://localhost:8000").rstrip("/")
    if not base_url.startswith(("http://", "https://")):
        raise ValueError("API_BASE_URL must start with http:// or https://")
    timeout = float(os.environ.get("API_REQUEST_TIMEOUT_SECONDS", "5"))
    if timeout <= 0:
        raise ValueError("API_REQUEST_TIMEOUT_SECONDS must be positive")
    return FrontendSettings(api_base_url=base_url, request_timeout_seconds=timeout)

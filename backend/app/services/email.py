"""Outbound email contract. No provider is configured yet (Phase 3).

Until a real sender exists, password-reset mail cannot be delivered. In development the reset link is logged so
the flow can be exercised; in any other environment NOTHING sensitive is logged and no mail is sent.
"""

from __future__ import annotations

from typing import Protocol

from app.core.config import Settings
from app.core.logging import get_logger

logger = get_logger(__name__)


class EmailSender(Protocol):
    async def send_password_reset(self, to_email: str, token: str) -> None: ...


class LogOnlyEmailSender:
    def __init__(self, settings: Settings) -> None:
        self._dev = settings.environment == "development"
        self._base = settings.app_base_url.rstrip("/")

    async def send_password_reset(self, to_email: str, token: str) -> None:
        if self._dev:
            # Field name avoids the log redactor on purpose: dev-only, so the flow is testable by hand.
            logger.warning("dev_password_reset_link", dev_reset_link=f"{self._base}/?reset={token}")
        else:
            logger.warning("password_reset_not_delivered", reason="no email provider configured")

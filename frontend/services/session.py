"""Typed wrapper over st.session_state. UI state only; the token stays server-side and is never rendered."""

from __future__ import annotations

from collections.abc import MutableMapping
from typing import Any

from services.api_client import User

_TOKEN, _USER, _PREVIEW = "tm_token", "tm_user", "tm_preview"
_TRIP, _FLASH, _WIZARD, _NEXT = "tm_trip", "tm_flash", "tm_wizard", "tm_next"
_DEST = "tm_destination"


class Session:
    def __init__(self, state: MutableMapping[str, Any] | None = None) -> None:
        if state is None:
            import streamlit as st

            state = st.session_state
        self._s = state

    # ---- identity
    @property
    def token(self) -> str | None:
        return self._s.get(_TOKEN)

    @property
    def user(self) -> User | None:
        raw = self._s.get(_USER)
        return User.model_validate(raw) if raw else None

    @property
    def authed(self) -> bool:
        return bool(self.token and self._s.get(_USER))

    @property
    def is_admin(self) -> bool:
        user = self.user
        return bool(user and user.role == "admin")

    def sign_in(self, token: str, user: User) -> None:
        self._s[_TOKEN] = token
        self._s[_USER] = user.model_dump()
        self._s[_PREVIEW] = False
        self._s.pop(_WIZARD, None)

    def sign_out(self) -> None:
        for key in (_TOKEN, _USER, _TRIP, _WIZARD, _PREVIEW):
            self._s.pop(key, None)

    # ---- preview (sample trip) mode
    @property
    def preview(self) -> bool:
        return bool(self._s.get(_PREVIEW))

    @preview.setter
    def preview(self, value: bool) -> None:
        self._s[_PREVIEW] = value

    # ---- selected trip, wizard draft, one-shot messages
    @property
    def trip_id(self) -> str | None:
        return self._s.get(_TRIP)

    @trip_id.setter
    def trip_id(self, value: str | None) -> None:
        self._s[_TRIP] = value

    @property
    def destination_slug(self) -> str | None:
        return self._s.get(_DEST)

    @destination_slug.setter
    def destination_slug(self, value: str | None) -> None:
        self._s[_DEST] = value

    @property
    def wizard(self) -> dict[str, Any]:
        return self._s.setdefault(_WIZARD, {})

    def clear_wizard(self) -> None:
        self._s.pop(_WIZARD, None)

    def flash(self, kind: str, text: str) -> None:
        self._s.setdefault(_FLASH, []).append((kind, text))

    def take_flashes(self) -> list[tuple[str, str]]:
        return list(self._s.pop(_FLASH, []))

    def go(self, page_path: str) -> None:
        """Ask app.py to open `page_path` on the next run (the page list may change first, e.g. after sign-in)."""
        self._s[_NEXT] = page_path

    def take_next(self) -> str | None:
        return self._s.pop(_NEXT, None)

    @property
    def can_view_plans(self) -> bool:
        return self.authed or self.preview

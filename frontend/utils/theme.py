"""Which look to use. Two themes: Indian (default) and Sky blue (the original look).

The choice lives in the Streamlit session (and in the page address as ?theme=..., so a reload keeps it).
UI_THEME sets the default for new visitors.
"""

from __future__ import annotations

from collections.abc import MutableMapping
from typing import Any

from services.config import get_frontend_settings

THEME_KEY = "tm_theme"
THEMES = {"india": "Indian", "sky": "Sky blue"}


def _state(state: MutableMapping[str, Any] | None) -> MutableMapping[str, Any]:
    if state is not None:
        return state
    import streamlit as st

    return st.session_state


def current(state: MutableMapping[str, Any] | None = None) -> str:
    code = _state(state).get(THEME_KEY)
    return code if code in THEMES else get_frontend_settings().ui_theme


def set_theme(code: str, state: MutableMapping[str, Any] | None = None) -> None:
    _state(state)[THEME_KEY] = code if code in THEMES else get_frontend_settings().ui_theme


def india_theme() -> bool:
    """True when the Indian colours are on top of the app. Layout and features are the same in both themes."""
    return current() != "sky"

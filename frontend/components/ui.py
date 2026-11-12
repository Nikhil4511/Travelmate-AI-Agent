"""Thin Python wrappers over the macros in templates/ui.html. Presentation only: no business logic, no API calls."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import streamlit as st

from utils.presentation import Badge
from utils.templates import macro


def html(markup: str) -> None:
    # `markup` always comes from our own templates (autoescaped), never from raw user text.
    st.markdown(markup, unsafe_allow_html=True)


def page_title(title: str, sub: str = "") -> None:
    html(macro("page_title", title, sub))


def section_title(text: str) -> None:
    html(macro("section_title", text))


def notice(kind: str, title: str, text: str) -> None:
    """kind: info | warn | demo | error | ok"""
    html(macro("notice", kind, title, text))


def sample_banner() -> None:
    notice("demo", "Sample data", "Prices, places and weather in this view are demo data, not real. "
           "Nothing is booked and nothing is saved to your account.")


def badge_html(badge: Badge) -> str:
    return macro("badge", badge.kind, badge.label)


def kpis(items: Sequence[tuple[str, str, str]]) -> None:
    cells = "".join(macro("kpi", label, value, hint) for label, value, hint in items)
    html(f'<div class="tm-grid">{cells}</div>')


def grid(cards: Sequence[str]) -> None:
    html(f'<div class="tm-grid">{"".join(cards)}</div>')


def stepper(steps: Sequence[str], current: int) -> None:
    html(macro("stepper", list(steps), current))


def card(name: str, *args: Any, **kwargs: Any) -> str:
    return macro(name, *args, **kwargs)

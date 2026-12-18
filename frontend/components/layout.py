"""Reusable layout components. Presentation only: no business logic."""

from __future__ import annotations

from dataclasses import dataclass

import streamlit as st

from utils.assets import load_css
from utils.templates import render

BRAND = "TravelMate AI"
TAGLINE = "Your Next Journey, Planned by AI."


@dataclass(frozen=True)
class StatusRow:
    name: str
    meta: str
    kind: str  # ok | warn | down
    label: str


def inject_styles() -> None:
    # The CSS comes from our own static files (trusted), never from user input.
    st.markdown(f"<style>{load_css()}</style>", unsafe_allow_html=True)


def render_header(badge_kind: str, badge_label: str) -> None:
    st.markdown(
        render("header.html", brand=BRAND, tagline=TAGLINE, badge_kind=badge_kind, badge_label=badge_label),
        unsafe_allow_html=True,
    )


def render_status_panel(title: str, message: str, rows: list[StatusRow]) -> None:
    st.markdown(render("status_panel.html", title=title, message=message, rows=rows), unsafe_allow_html=True)

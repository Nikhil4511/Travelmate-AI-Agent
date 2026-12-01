"""App shell: brand bar, top navigation, flash messages, footer, and helpers every page uses."""

from __future__ import annotations

import html
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

import streamlit as st

from components import ui
from services.api_client import ApiClient, ApiError, ApiUnavailable
from services.config import get_frontend_settings
from services.session import Session
from utils.assets import load_css


def inject_styles() -> None:
    # The CSS comes from our own static files (trusted), never from user input.
    st.markdown(f"<style>{load_css()}</style>", unsafe_allow_html=True)


@contextmanager
def api() -> Iterator[ApiClient]:
    settings = get_frontend_settings()
    client = ApiClient(settings.api_base_url, settings.request_timeout_seconds, token=Session().token)
    try:
        yield client
    finally:
        client.close()


def call[T](action: Callable[[ApiClient], T], *, quiet: bool = False) -> T | None:
    """Run an API call; turn failures into friendly messages. Returns None on failure (the page keeps rendering).

    An expired session signs the user out and sends them to the sign-in page.
    """
    session = Session()
    try:
        with api() as client:
            return action(client)
    except ApiError as exc:
        if exc.unauthenticated and session.authed:
            session.sign_out()
            session.flash("warn", "Your session has ended. Please sign in again.")
            st.rerun()
        if not quiet:
            ui.notice("error", "Could not complete that", exc.message)
    except ApiUnavailable:
        if not quiet:
            ui.notice("error", "Service unavailable", "We could not reach TravelMate. Please try again shortly.")
    return None


NAV_ICONS = {
    "pages/dashboard.py": "home", "pages/landing.py": "home", "pages/assistant.py": "chat",
    "pages/create_trip.py": "suitcase", "pages/workspace.py": "planning", "pages/flights_hotels.py": "plane",
    "pages/itinerary.py": "calendar", "pages/trip_map.py": "pin", "pages/explorer.py": "compass",
    "pages/budget.py": "coin", "pages/community.py": "people", "pages/checkout.py": "card",
    "pages/chat.py": "chat", "pages/saved_trips.py": "bookmark", "pages/profile.py": "user",
    "pages/admin.py": "shield", "pages/auth.py": "user", "pages/guide.py": "compass",
}
TAB_LABELS = {"Dashboard": "Home", "Flights & hotels": "Flights & Hotels", "Plan with chat": "Plan with chat"}


def top_nav(pages: list[tuple[Any, str, str]], more: list[tuple[Any, str, str]] | None = None,
            current: str | None = None) -> None:
    """Slim brand bar on top, then a row of icon-over-label tabs (each page is one tab; the rest sit under More)."""
    session = Session()
    user = session.user
    right = f"Hi, {user.name}" if user else "Plan trips across India"
    with st.container(key="tm_header"):
        brand, who = st.columns([1, 1], vertical_alignment="center")
        brand.markdown(
            '<span class="tm-logo"><span class="tm-logo-mark" aria-hidden="true">✈</span>TravelMate AI</span>'
            '<span class="tm-tagline">Plan your trip in India</span>',
            unsafe_allow_html=True)
        who.markdown(f'<span class="tm-user">{html.escape(right)}</span>', unsafe_allow_html=True)
    with st.container(key="tm_tabs"):
        cols = st.columns(len(pages) + (1 if more else 0))
        for i, (col, (page, label, path)) in enumerate(zip(cols, pages, strict=False)):
            on = current is not None and getattr(page, "url_path", None) == current
            with (col, st.container(key=f"{'tabon' if on else 'tab'}_{i}"),
                  st.container(key=f"nav_{NAV_ICONS.get(path, 'home')}")):
                st.page_link(page, label=TAB_LABELS.get(label, label))
        if more:
            more_on = current is not None and any(getattr(p, "url_path", None) == current for p, _, _ in more)
            with (cols[-1], st.container(key=f"{'tabon' if more_on else 'tab'}_more"), st.container(key="nav_more"),
                  st.popover("More")):
                for page, label, _path in more:
                    st.page_link(page, label=label)


def flashes() -> None:
    for kind, text in Session().take_flashes():
        ui.notice(kind, "", text)


def footer() -> None:
    ui.html(
        '<div class="tm-footer">TravelMate AI · Weather by Open-Meteo.com (CC BY 4.0) · '
        "Place data © OpenStreetMap contributors (ODbL) · "
        "AI suggestions can be wrong: check details before you book.</div>"
    )
    with st.container(key="tm_footer_links"):
        left, mid, _rest = st.columns([1, 1, 4])
        left.page_link("pages/legal.py", label="Terms & Privacy")
        mid.page_link("pages/guide.py", label="How to plan")


def need_plan_access(go_to: Callable[[str], None] | None = None) -> bool:
    """Plan pages call this first. False = the page should stop (a call-to-action was already shown)."""
    session = Session()
    if session.can_view_plans:
        return True
    ui.notice("info", "Sign in to continue", "This page shows your trip plan. Sign in to see your trips.")
    if st.button("Sign in", type="primary", key="gate_signin"):
        st.switch_page("pages/auth.py")
    return False

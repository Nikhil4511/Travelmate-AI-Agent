"""App shell: brand bar, top navigation, flash messages, footer, and helpers every page uses."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

import streamlit as st

from components import ui
from services.api_client import ApiClient, ApiError, ApiUnavailable
from services.config import get_frontend_settings
from services.session import Session
from utils.assets import load_css
from utils.templates import macro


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


def top_nav(pages: list[tuple[Any, str]]) -> None:
    session = Session()
    user = session.user
    right = f"Signed in as {user.name}" if user else ("Sample preview" if session.preview else "")
    ui.html(macro("brandbar", right))
    st.markdown('<div class="tm-navrow"></div>', unsafe_allow_html=True)
    with st.container(key="tm_nav"):
        cols = st.columns(len(pages))
        for col, (page, label) in zip(cols, pages, strict=True):
            with col:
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


def need_plan_access(go_to: Callable[[str], None] | None = None) -> bool:
    """Plan pages call this first. False = the page should stop (a call-to-action was already shown)."""
    session = Session()
    if session.can_view_plans:
        return True
    ui.notice("info", "Sign in to continue",
              "This page shows your trip plan. Sign in, or open the sample trip to look around.")
    left, right = st.columns(2)
    if left.button("Open the sample trip", type="primary", key="gate_sample"):
        session.preview = True
        st.rerun()
    if right.button("Sign in", key="gate_signin"):
        st.switch_page("pages/auth.py")
    return False

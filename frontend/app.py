"""TravelMate AI: Streamlit entry point. Builds the page list for the current visitor and runs the chosen page."""

from __future__ import annotations

import streamlit as st

from components import shell
from services.session import Session

st.set_page_config(page_title="TravelMate AI", page_icon="✈️", layout="wide", initial_sidebar_state="collapsed")

PLAN_PAGES = [
    ("pages/workspace.py", "Planning", "planning"), ("pages/explorer.py", "Explore", "explore"),
    ("pages/flights_hotels.py", "Flights & hotels", "flights-hotels"),
    ("pages/checkout.py", "Book", "book"), ("pages/community.py", "Community", "community"),
    ("pages/itinerary.py", "Itinerary", "itinerary"), ("pages/trip_map.py", "Map", "map"),
    ("pages/budget.py", "Budget", "budget"), ("pages/chat.py", "Assistant", "assistant"),
]


def build_pages() -> list[tuple[st.Page, str, str]]:
    session = Session()
    entries: list[tuple[str, str, str, bool]] = []
    if session.authed:
        entries += [("pages/dashboard.py", "Dashboard", "dashboard", True)]
        entries += [("pages/create_trip.py", "New trip", "new-trip", False)]
        entries += [(p, label, slug, False) for p, label, slug in PLAN_PAGES]
        entries += [("pages/saved_trips.py", "Saved trips", "saved-trips", False)]
        entries += [("pages/profile.py", "Profile", "profile", False)]
        if session.is_admin:
            entries.append(("pages/admin.py", "Admin", "admin", False))
    else:
        entries += [("pages/landing.py", "Home", "", True)]
        if session.preview:
            entries += [(p, label, slug, False) for p, label, slug in PLAN_PAGES]
        entries.append(("pages/auth.py", "Sign in", "sign-in", False))
    return [
        (st.Page(path, title=label, url_path=slug or None, default=default), label, path)
        for path, label, slug, default in entries
    ]


def main() -> None:
    shell.inject_styles()
    pages = build_pages()
    session = Session()
    target = session.take_next()
    for page, _, path in pages:
        if target and path == target:
            st.switch_page(page)
    nav = st.navigation([page for page, _, _ in pages], position="hidden")
    shell.top_nav([(page, label) for page, label, _ in pages])
    shell.flashes()
    nav.run()
    shell.footer()


main()

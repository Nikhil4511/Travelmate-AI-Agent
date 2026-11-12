"""Page 12: Saved trips (list, open, duplicate, delete; PDF export arrives with integration)."""

from __future__ import annotations

import streamlit as st

from components import shell, ui
from services.api_client import Trip, TripPage
from services.session import Session
from utils.sanitize import md_escape

PAGE_SIZE = 8
session = Session()
if not session.authed:
    st.stop()

ui.page_title("Saved trips", "Everything you have planned in one place.")
offset = int(st.session_state.get("saved_offset", 0))
page: TripPage | None = shell.call(lambda c: c.list_trips(limit=PAGE_SIZE, offset=offset))
if page is None:
    st.stop()


@st.dialog("Delete this trip?")
def confirm_delete(trip: Trip) -> None:
    st.write(f"“{trip.title}” will be removed from your account. This cannot be undone.")
    left, right = st.columns(2)
    if left.button("Cancel", key=f"cancel_{trip.id}"):
        st.rerun()
    if right.button("Delete", type="primary", key=f"confirm_{trip.id}"):
        if shell.call(lambda c: c.delete_trip(trip.id) or True) is not None:
            session.flash("ok", f"Deleted “{trip.title}”.")
            st.rerun()


if not page.items:
    if offset:
        st.session_state["saved_offset"] = max(offset - PAGE_SIZE, 0)
        st.rerun()
    ui.notice("info", "No saved trips yet", "Plan your first trip and it will appear here.")
    if st.button("Plan a trip", type="primary"):
        session.go("pages/create_trip.py")
        st.rerun()
    st.stop()

query = st.text_input("Search this page", placeholder="Filter by title or destination", max_chars=100).strip().lower()
shown = [t for t in page.items if query in t.title.lower() or query in t.destination_name.lower()]
if not shown:
    ui.notice("info", "No matches", "Nothing on this page matches your search.")

for trip in shown:
    with st.container(border=True):
        left, right = st.columns([3, 2], vertical_alignment="center")
        dates = f"{trip.start_date:%d %b} to {trip.end_date:%d %b %Y}"
        left.markdown(f"**{md_escape(trip.title)}**  \n{md_escape(trip.destination_name)} · {dates}"
                      f" · {trip.travelers} traveller(s)")
        b1, b2, b3, b4 = right.columns(4)
        if b1.button("Open", key=f"o_{trip.id}", width="stretch"):
            session.trip_id = trip.id
            session.go("pages/workspace.py")
            st.rerun()
        if b2.button("Copy", key=f"d_{trip.id}", width="stretch", help="Duplicate this trip"):
            if shell.call(lambda c, t=trip: c.duplicate_trip(t.id)) is not None:
                session.flash("ok", f"Duplicated “{trip.title}”.")
                st.rerun()
        b3.button("PDF", key=f"p_{trip.id}", disabled=True, width="stretch",
                  help="PDF export arrives with the next release.")
        if b4.button("Delete", key=f"x_{trip.id}", width="stretch"):
            confirm_delete(trip)

prev_col, info_col, next_col = st.columns([1, 2, 1], vertical_alignment="center")
if prev_col.button("Previous", disabled=offset == 0):
    st.session_state["saved_offset"] = max(offset - PAGE_SIZE, 0)
    st.rerun()
info_col.caption(f"Showing {offset + 1} to {offset + len(page.items)} of {page.total}")
if next_col.button("Next", disabled=offset + PAGE_SIZE >= page.total):
    st.session_state["saved_offset"] = offset + PAGE_SIZE
    st.rerun()

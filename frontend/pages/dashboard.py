"""Page 3: Dashboard."""

from __future__ import annotations

from datetime import date

import streamlit as st

from components import shell, ui
from services.api_client import Trip, TripPage
from services.session import Session
from utils.templates import macro

session = Session()
user = session.user
if user is None:
    st.stop()

ui.page_title(f"Hello, {user.name}", "Here is where your trips stand.")
page: TripPage | None = shell.call(lambda c: c.list_trips(limit=50))
trips: list[Trip] = page.items if page else []
today = date.today()
upcoming = sorted((t for t in trips if t.end_date >= today), key=lambda t: t.start_date)
next_trip = upcoming[0] if upcoming else None
days_to = (next_trip.start_date - today).days if next_trip else None

ui.kpis([
    ("Trips", str(page.total if page else 0), "saved in your account"),
    ("Upcoming", str(len(upcoming)), "not finished yet"),
    ("Next trip", (f"in {days_to} days" if days_to and days_to > 0 else "underway") if next_trip else "None yet",
     next_trip.destination_name if next_trip else "Create one below"),
])


def trip_card(trip: Trip) -> str:
    return macro("trip_card", {
        "title": trip.title, "destination": trip.destination_name,
        "dates": f"{trip.start_date:%d %b} to {trip.end_date:%d %b %Y}",
        "travelers": f"{trip.travelers} traveller{'s' if trip.travelers != 1 else ''}",
        "nights": f"{trip.nights} night{'s' if trip.nights != 1 else ''}",
        "status": trip.status.replace("_", " ").title(),
        "badge_kind": "ok" if trip.status in ("planned", "complete") else "info"})


ui.section_title("Upcoming trips")
if upcoming:
    ui.grid([trip_card(t) for t in upcoming[:6]])
    for trip in upcoming[:6]:
        if st.button(f"Open {trip.title}", key=f"open_{trip.id}"):
            session.trip_id = trip.id
            session.go("pages/workspace.py")
            st.rerun()
else:
    ui.notice("info", "No trips yet", "Create your first trip, or open the sample trip to see a finished plan.")

ui.section_title("Quick start")
with st.form("dash_quick", border=False):
    left, right = st.columns([4, 1], vertical_alignment="bottom")
    destination = left.text_input("Destination", placeholder="Where to next?", max_chars=120)
    go = right.form_submit_button("Start", type="primary", width="stretch")
if go:
    if destination.strip():
        session.wizard["destination_name"] = destination.strip()
    session.go("pages/create_trip.py")
    st.rerun()
if st.button("Open the sample trip", key="dash_sample"):
    session.preview = True
    session.go("pages/itinerary.py")
    st.rerun()

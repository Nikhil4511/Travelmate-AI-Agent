"""Page 3: Dashboard."""

from __future__ import annotations

from datetime import date, timedelta

import streamlit as st

from components import ideas as ideas_ui
from components import pictures, quick_plan, shell, ui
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

if next_trip:
    when = f"Starts in {days_to} days" if days_to and days_to > 0 else "Your trip is underway"
    pictures.hero(next_trip.destination_name, when)
    if st.button(f"Open {next_trip.title}", key="dash_hero_open", type="primary"):
        session.trip_id = next_trip.id
        session.go("pages/workspace.py")
        st.rerun()

ui.kpis([
    ("Trips", str(page.total if page else 0), "saved in your account"),
    ("Upcoming", str(len(upcoming)), "not finished yet"),
    ("Next trip", (f"in {days_to} days" if days_to and days_to > 0 else "underway") if next_trip else "None yet",
     next_trip.destination_name if next_trip else "Create one below"),
])


ui.section_title("Upcoming trips")
if upcoming:
    shown = upcoming[:6]
    for row_start in range(0, len(shown), 3):
        for col, trip in zip(st.columns(3), shown[row_start:row_start + 3], strict=False):
            n, who = trip.nights, trip.travelers
            when = f"{trip.start_date:%d %b} to {trip.end_date:%d %b %Y}"
            label = (f"**{trip.title}**\n\n{trip.destination_name} · {when}\n\n"
                     f"{who} traveller{'s' if who != 1 else ''} · {n} night{'s' if n != 1 else ''}"
                     f" · {trip.status.replace('_', ' ').title()}")
            with col, st.container(key=f"tripcard_{trip.id}"):
                if st.button(label, key=f"open_{trip.id}", width="stretch", help="Open this trip"):
                    session.trip_id = trip.id
                    session.go("pages/workspace.py")
                    st.rerun()
else:
    ui.notice("info", "No trips yet", "Fill the form below: where from and where to. We plan the rest.")

if st.button("New here? See how to plan a trip", key="dash_guide"):
    session.go("pages/guide.py")
    st.rerun()
ui.section_title("New trip")
with st.container(key="dash_search"):
    options = quick_plan.options_row("dash")
    with st.form("dash_quick", border=False):
        c1, c2, c3, c4, c5 = st.columns([1.6, 1.6, 1.2, 1.2, 0.9], vertical_alignment="bottom")
        origin = c1.text_input("Travelling from", placeholder="Delhi, Etawah, Pune...", max_chars=120)
        destination = c2.text_input("Where to?", placeholder="Goa, Jaipur, Manali...", max_chars=120)
        start = c3.date_input("Check in", value=today + timedelta(days=30), min_value=today)
        end = c4.date_input("Check out", value=today + timedelta(days=34), min_value=today)
        go = c5.form_submit_button("Plan trip", type="primary", width="stretch")
if go:
    found = quick_plan.problems(origin, destination, start, end)
    for message in found:
        ui.notice("warn", "Almost there", message)
    if not found and quick_plan.india_gate(session, origin, destination):
        quick_plan.create_and_start(session, origin=origin, destination=destination, start=start, end=max(end, start),
                                     adults=int(options["adults"]), currency=str(options["currency"]),
                                     preferences=quick_plan.preferences_from(options))
ui.section_title("Plan with chat")
if st.button("Plan your trip", key="dash_chat", type="primary"):
    session.go("pages/assistant.py")
    st.rerun()

ideas = shell.call(lambda c: c.destinations(), quiet=True) or []
if ideas:
    ui.section_title("Ideas for your next trip")
    ideas_ui.render(ideas[:6], prefix="dash", session=session)

ui.section_title("Travel smart")
ui.html(macro("tip_tiles", [
    ("Check the season", "India's weather changes by region. Check the best time to go before you book."),
    ("Book trains early", "Popular trains fill up weeks ahead. Book once your dates are fixed."),
    ("Carry ID and cash", "Keep a government ID for hotels and entry tickets, and some cash for small shops."),
    ("Leave a buffer", "Plan fewer places per day than you think. Roads and queues take time."),
]))

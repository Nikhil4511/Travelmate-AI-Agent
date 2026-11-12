"""Page 1: Landing."""

from __future__ import annotations

import streamlit as st

from components import ui
from services.session import Session
from utils.templates import macro

session = Session()

ui.html(macro("hero", "AI trip planning", "Your next journey, planned by AI.",
              "Tell us where and when. A team of specialist agents researches, compares and drafts a day-by-day plan, "
              "and shows you exactly which data is real and which is a sample."))

st.write("")
with st.form("quick_start", border=False):
    left, right = st.columns([4, 1], vertical_alignment="bottom")
    destination = left.text_input("Where do you want to go?", placeholder="Lisbon, Kyoto, Cape Town...", max_chars=120)
    go = right.form_submit_button("Plan this trip", type="primary", width="stretch")
if go:
    if destination.strip():
        session.wizard["destination_name"] = destination.strip()
    session.go("pages/create_trip.py" if session.authed else "pages/auth.py")
    st.rerun()

cols = st.columns(2)
if cols[0].button("See a sample trip plan", key="landing_sample", width="stretch"):
    session.preview = True
    session.go("pages/itinerary.py")
    st.rerun()
if not session.authed and cols[1].button("Create a free account", key="landing_register", width="stretch"):
    session.go("pages/auth.py")
    st.rerun()

ui.section_title("Places people plan trips to")
ui.grid([macro("dest_card", name, country) for name, country in [
    ("Lisbon", "Portugal"), ("Kyoto", "Japan"), ("Cape Town", "South Africa"),
    ("Reykjavik", "Iceland"), ("Mexico City", "Mexico"), ("Bali", "Indonesia")]])

ui.section_title("How it works")
ui.grid([
    macro("feature_card", "1", "Describe your trip",
          "Dates, travellers, budget and what you enjoy. Skip anything you like."),
    macro("feature_card", "2", "Agents do the research",
          "Flights, hotels, weather and places are looked up in parallel. A reviewer checks the plan."),
    macro("feature_card", "3", "Review, adjust, go",
          "Open the itinerary, map and budget. You decide what to book; we never book for you."),
])

ui.section_title("Honest by design")
ui.grid([
    macro("info_card", "Real data is labelled", [
        "Weather comes from Open-Meteo and places from OpenStreetMap. Each item shows where it came from."], True),
    macro("info_card", "Samples are never passed off as real", [
        "Flight and hotel prices stay hidden until a live provider is connected. Samples are clearly marked."], True),
    macro("info_card", "AI notes are marked unverified", [
        "Destination tips written by the AI carry an 'unverified' label. Please check details before booking."], True),
])

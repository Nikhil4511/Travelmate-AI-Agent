"""Page 8: Itinerary."""

from __future__ import annotations

import streamlit as st

from components import ui
from components.plan_page import load_plan
from components.trip_map import render_trip_map
from services import plan as P
from utils.presentation import badge_for
from utils.templates import macro

plan = load_plan()
if plan is None:
    st.stop()

ui.page_title("Itinerary", "Your day-by-day plan.")
days = P.itinerary_days(plan)
if not days:
    ui.notice("info", "No itinerary", "This plan has no itinerary.")
    st.stop()

text_lines = []
for d in days:
    w = d["weather"]["weather"] if d["weather"] else None
    g = d["geography"]
    when = f"{d['date']:%a %d %b}" if d["date"] else ""
    view = {
        "number": d["number"], "date_text": when,
        "weather_text": f"{w['condition']}, {w['temp_min_c']}° to {w['temp_max_c']}°C" if w else "",
        "weather_kind": badge_for(str(w["provenance"])).kind if w else "info",
        "geography_text": (f"About {g['total_travel_km']:.1f} km of travel" if g and "total_travel_km" in g else ""),
        "activities": [],
    }
    text_lines.append(f"Day {d['number']} {when}")
    for a in d["activities"]:
        place = a.get("place")
        pb = badge_for(str(place["provenance"])) if place else None
        view["activities"].append({
            "time": f"{a.get('start_time', '')}-{a.get('end_time', '')}", "title": a.get("title", ""),
            "place_name": place["name"] if place else "", "place_badge": pb.label if pb else "",
            "place_badge_kind": pb.kind if pb else "info", "notes": a.get("notes", "")})
        text_lines.append(f"  {view['activities'][-1]['time']} {a.get('title', '')}")
    ui.html(macro("timeline_day", view))

ui.section_title("Map of your days")
render_trip_map(plan, key="itinerary", height=420)

with st.expander("Copy as text"):
    st.code("\n".join(text_lines), language=None)  # st.code has a built-in copy button
st.button("Regenerate", disabled=True, help="Available when planning runs are connected (next release).")

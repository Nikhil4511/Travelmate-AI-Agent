"""The trip map, shared by the Map page, the Itinerary page and the planning workspace.

Stops come from the day-by-day plan; if there is no itinerary yet it shows the real places that were found. Lines join
stops in order and are NOT routes (there is no routing service), which the caption says.
"""

from __future__ import annotations

import folium
import streamlit as st
from streamlit_folium import st_folium

from components import ui
from services import plan as P
from services.plan import Plan

COLOURS = ["blue", "red", "green", "purple", "orange", "cadetblue", "darkred"]
LINES = ["#2563eb", "#dc2626", "#16a34a", "#9333ea", "#ea580c", "#0891b2", "#9f1239"]


def _has_xy(place: dict) -> bool:
    return place.get("latitude") is not None and place.get("longitude") is not None


def _located(plan: Plan) -> tuple[list[tuple[dict, list[dict]]], bool]:
    """(days with their located places, whether these are only discovered places and not a day-by-day plan)."""
    days = P.itinerary_days(plan)
    located = []
    for d in days:
        stops = [a["place"] for a in d["activities"] if a.get("place") and _has_xy(a["place"])]
        located.append((d, stops))
    if any(stops for _, stops in located):
        return located, False
    found = [p for p in (P.section(plan, "places") or {}).get("places", [])
             if isinstance(p, dict) and p.get("latitude") is not None and p.get("longitude") is not None]
    return ([({"number": 1}, found)] if found else []), True


def render_trip_map(plan: Plan, *, key: str, height: int = 460) -> bool:
    """Draw the map. Returns False (after saying why) when there is nothing to show."""
    located, only_found = _located(plan)
    points = [p for _, ps in located for p in ps]
    if not points:
        ui.notice("info", "Nothing to map", "This plan has no places with known locations.")
        return False
    if only_found:
        ui.notice("info", "Showing discovered places",
                  "There is no day-by-day plan yet, so the map shows the places found near your destination.")
    choice = "All days"
    if not only_found:
        choice = st.selectbox("Show on map", ["All days"] + [f"Day {d['number']}" for d, ps in located if ps],
                              key=f"map_day_{key}")
    m = folium.Map(location=[points[0]["latitude"], points[0]["longitude"]], zoom_start=13, tiles="OpenStreetMap")
    shown: list[tuple[float, float]] = []
    for i, (d, ps) in enumerate(located):
        if choice != "All days" and choice != f"Day {d['number']}":
            continue
        coords = [(p["latitude"], p["longitude"]) for p in ps]
        shown += coords
        for n, p in enumerate(ps, 1):
            folium.Marker(coords[n - 1], tooltip=f"Day {d['number']}, stop {n}: {p['name']}",
                          icon=folium.Icon(color=COLOURS[i % len(COLOURS)])).add_to(m)
        if len(coords) > 1:
            folium.PolyLine(coords, color=LINES[i % len(LINES)], weight=3,
                            tooltip="Straight lines between stops, not a route").add_to(m)
    m.fit_bounds(shown or [(p["latitude"], p["longitude"]) for p in points])
    st_folium(m, height=height, use_container_width=True, returned_objects=[], key=f"map_{key}")
    st.caption("Each colour is one day; lines join stops in order and are not walking or driving routes. "
               "Map data © OpenStreetMap contributors.")
    if any(p.get("provenance") == "demo" for p in points):
        ui.notice("demo", "Sample places", "Positions are sample data, not real places.")
    return True

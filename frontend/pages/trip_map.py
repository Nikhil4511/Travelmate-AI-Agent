"""Page 9: Map."""

from __future__ import annotations

import folium
import streamlit as st
from streamlit_folium import st_folium

from components import ui
from components.plan_page import load_plan
from services import plan as P

plan = load_plan()
if plan is None:
    st.stop()

ui.page_title("Map", "Places and daily routes.")
days = P.itinerary_days(plan)
located = [(d, [a["place"] for a in d["activities"] if a.get("place")]) for d in days]
points = [p for _, ps in located for p in ps]
if not points:
    ui.notice("info", "Nothing to map", "No itinerary stops with known locations.")
    st.stop()

choice = st.selectbox("Day", ["All days"] + [f"Day {d['number']}" for d, _ in located])
colours = ["#2563eb", "#dc2626", "#16a34a", "#9333ea", "#ea580c", "#0891b2", "#be185d"]
m = folium.Map(location=[points[0]["latitude"], points[0]["longitude"]], zoom_start=13, tiles="OpenStreetMap")
for i, (d, ps) in enumerate(located):
    if choice != "All days" and choice != f"Day {d['number']}":
        continue
    colour = colours[i % len(colours)]
    coords = [(p["latitude"], p["longitude"]) for p in ps]
    for n, p in enumerate(ps, 1):
        folium.Marker(coords[n - 1], tooltip=f"Day {d['number']}.{n} {p['name']}",
                      icon=folium.Icon(color="blue")).add_to(m)
    if len(coords) > 1:
        folium.PolyLine(coords, color=colour, weight=3, tooltip="Straight lines between stops, not a route").add_to(m)
m.fit_bounds([(p["latitude"], p["longitude"]) for p in points])
st_folium(m, height=460, use_container_width=True, returned_objects=[])
st.caption("Lines join stops in order; they are not walking or driving routes. Map data © OpenStreetMap contributors.")
if any(p.get("provenance") == "demo" for p in points):
    ui.notice("demo", "Sample places", "Positions are sample data, not real places.")

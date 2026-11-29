"""Page 7: Flights and hotels."""

from __future__ import annotations

import streamlit as st

from components import ui
from components.plan_page import load_plan
from services import plan as P
from utils.sanitize import md_escape
from utils.templates import macro

plan = load_plan()
if plan is None:
    st.stop()

ui.page_title("Flights and hotels", "Options the planner compared.")
tab_f, tab_h = st.tabs(["Flights", "Hotels"])
with tab_f:
    flights = P.flight_rows(plan)
    if not flights:
        st.info("No flights in this plan.")
    else:
        summary = P.flight_summary(plan)
        if summary:
            ui.html(macro("flight_summary", summary))
        order = st.selectbox("Sort by", ["Planner's order", "Price", "Shortest", "Fewest stops"], key="f_sort")
        nonstop = st.checkbox("Non-stop only", key="f_nonstop")
        rows = [f for f in flights if not nonstop or f.stops == 0]
        keys = {"Price": lambda f: f.sort_price, "Shortest": lambda f: f.minutes, "Fewest stops": lambda f: f.stops}
        if order in keys:
            rows = sorted(rows, key=keys[order])
        for f in rows:
            ui.html(macro("flight_row", f))
        if not rows:
            st.info("No flights match the filter.")
with tab_h:
    hotels = P.hotel_rows(plan)
    if not hotels:
        st.info("No hotels in this plan.")
    else:
        order = st.selectbox("Sort by", ["Planner's order", "Price"], key="h_sort")
        rows = sorted(hotels, key=lambda h: h.sort_price) if order == "Price" else hotels
        for h in rows:
            ui.html(macro("hotel_row", h))
for w in plan.get("warnings", []):
    if "booking" in w.lower() or "rating" in w.lower():
        st.caption(md_escape(str(w)))

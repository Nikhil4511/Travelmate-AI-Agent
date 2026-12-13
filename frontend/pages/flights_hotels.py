"""Page 7: Flights and hotels."""

from __future__ import annotations

import streamlit as st

from components import ui
from components.plan_page import load_plan
from components.trains import IRCTC_URL, TRAIN_NOTE
from services import plan as P
from utils.i18n import t
from utils.sanitize import md_escape
from utils.templates import macro

plan = load_plan()
if plan is None:
    st.stop()

ui.page_title("Flights and hotels", "Options the planner compared.")
tab_f, tab_h, tab_t = st.tabs([t("Flights"), t("Hotels"), t("Trains")])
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
with tab_t:
    request = plan.get("request") or {}
    origin, place = str(request.get("origin") or "").strip(), str(request.get("destination") or "").strip()
    if origin and place:
        ui.section_title(t("Trains between {origin} and {destination}", origin=origin, destination=place))
    st.write(t(TRAIN_NOTE))
    if origin and place:
        st.caption(t("On IRCTC, enter these two places and your travel date:"))
        left, right = st.columns(2)
        left.metric(t("From"), origin)
        right.metric(t("To"), place)
    st.link_button(t("Check seats on IRCTC"), IRCTC_URL, type="primary")
    st.caption(t("Opens the IRCTC website in a new tab. TravelMate does not book trains."))
for w in plan.get("warnings", []):
    if "booking" in w.lower() or "rating" in w.lower():
        st.caption(md_escape(str(w)))

"""Page 9: Map."""

from __future__ import annotations

import streamlit as st

from components import ui
from components.plan_page import load_plan
from components.trip_map import render_trip_map

plan = load_plan()
if plan is None:
    st.stop()

ui.page_title("Map", "Places and daily routes.")
render_trip_map(plan, key="page")

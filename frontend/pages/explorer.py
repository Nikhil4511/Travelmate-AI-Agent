"""Page 6: Destination explorer."""

from __future__ import annotations

import streamlit as st

from components import ui
from components.plan_page import load_plan
from services import plan as P
from utils.presentation import badge_for
from utils.sanitize import md_escape
from utils.templates import macro

plan = load_plan()
if plan is None:
    st.stop()

dest = plan.get("destination") or {}
ui.page_title(f"Explore {dest.get('destination', 'the destination')}", "Notes, weather and places.")
if dest:
    ui.notice("info", "AI notes (unverified)",
              "These notes come from the model's general knowledge, with no sources. Check anything important.")
    st.markdown(md_escape(str(dest.get("overview", ""))))
    cols = st.columns(2)
    cols[0].html(macro("list_card", "Attractions", dest.get("attractions", [])))
    cols[1].html(macro("list_card", "Hidden gems", dest.get("hidden_gems", [])))
    cols[0].html(macro("list_card", "Best seasons", dest.get("best_seasons", [])))
    cols[1].html(macro("list_card", "Cultural notes", dest.get("cultural_notes", [])))

ui.section_title("Weather")
days = P.weather_days(plan)
if not days:
    st.info("No weather in this plan.")
for d in days:
    badge = badge_for(d["provenance"])
    rain = f", rain {d['rain']}%" if d["rain"] is not None else ""
    st.markdown(f"**{d['day']}** · {d['min']}° to {d['max']}°C{rain} · {md_escape(str(d['condition']))} · "
                f"{md_escape(str(d['kind']))} · _{badge.label}_")

ui.section_title("Places")
places = (P.section(plan, "places") or {}).get("places", [])
cats = sorted({p.get("category", "other") for p in places})
pick = st.multiselect("Category", cats, default=cats)
for p in places:
    if p.get("category", "other") in pick:
        b = badge_for(str(p.get("provenance")))
        st.markdown(f"- **{md_escape(p['name'])}** ({md_escape(str(p.get('category')))}) · _{b.label}_")
attr = (P.section(plan, "places") or {}).get("attribution")
if attr:
    st.caption(md_escape(str(attr)))

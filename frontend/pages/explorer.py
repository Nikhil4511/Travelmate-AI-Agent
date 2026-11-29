"""Page 6: Destination explorer."""

from __future__ import annotations

from urllib.parse import urlencode

import streamlit as st

from components import explore_cards, ui
from components.plan_page import load_plan
from services import plan as P
from utils.presentation import badge_for
from utils.sanitize import md_escape

plan = load_plan()
if plan is None:
    st.stop()

dest = plan.get("destination") or {}
ui.page_title(f"Explore {dest.get('destination', 'the destination')}",
              "Places, seasons and culture for your trip, with photos.")
if dest:
    st.caption("Notes below are written by the AI from general knowledge. Photos are shown only when their source "
               "mentions your destination. Use Read more to check anything important.")
    st.markdown(md_escape(str(dest.get("overview", ""))))
    name = str(dest.get("destination") or "")
    explore_cards.section("Attractions", "place", name, list(dest.get("attractions", [])))
    explore_cards.section("Hidden gems", "place", name, list(dest.get("hidden_gems", [])))
    explore_cards.section("Best seasons", "season", name, list(dest.get("best_seasons", [])))
    explore_cards.section("Cultural notes", "culture", name, list(dest.get("cultural_notes", [])))

ui.section_title("Weather")
days = P.weather_days(plan)
if not days:
    st.info("No weather in this plan.")
for d in days:
    badge = badge_for(d["provenance"])
    rain = f", rain {d['rain']}%" if d["rain"] is not None else ""
    st.markdown(f"**{d['day']}** · {d['min']}° to {d['max']}°C{rain} · {md_escape(str(d['condition']))} · "
                f"{md_escape(str(d['kind']))} · _{badge.label}_")

ui.section_title(f"Read more about {dest.get('destination', 'your trip')}")
place = str(dest.get("destination") or "").strip()
if place:
    topics = [("Things to do", f"things to do in {place}"), ("Where to eat", f"best local food in {place}"),
              ("Getting around", f"how to get around {place}"), ("Travel tips", f"{place} travel tips"),
              ("Best time to visit", f"best time to visit {place}")]
    st.caption("Each button opens a DuckDuckGo search in a new tab. These are web results, not checked by TravelMate.")
    for col, (label, words) in zip(st.columns(len(topics)), topics, strict=True):
        col.link_button(label, "https://duckduckgo.com/?" + urlencode({"q": words, "ia": "web"}), width="stretch")

ui.sources(P.source_lines(plan))

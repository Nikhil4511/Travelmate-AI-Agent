"""Page 1: Landing."""

from __future__ import annotations

from datetime import date, timedelta

import streamlit as st

from components import ideas as ideas_ui
from components import quick_plan, shell, trains, ui
from services.session import Session
from utils.i18n import t
from utils.templates import macro

session = Session()

ui.html(macro("scene_hero", t("Discover India, one trip at a time"),
              t("Tell us where you are going. We plan flights, a stay, places and a day-by-day "
                "itinerary with a map."),
              t("Real places, real routes")))
if st.button(t("New here? See how to plan a trip"), key="land_guide"):
    session.go("pages/guide.py")
    st.rerun()
MODES = ["Whole trip", "Flights", "Stays", "Trains", "Places"]

go = False
with st.container(key="sk_search"):
    mode = st.pills(t("What are you planning?"), MODES, default="Whole trip", key="land_mode",
                    format_func=t, label_visibility="collapsed") or "Whole trip"
    if mode == "Trains":
        trains.panel()
    else:
        if mode != "Whole trip":
            st.caption(t("Flights, stays and places are planned together with your whole trip."))
        options = quick_plan.options_row("land")
        with st.form("quick_start", border=False):
            c1, c2, c3, c4, c5 = st.columns([1.6, 1.6, 1.2, 1.2, 0.9], vertical_alignment="bottom")
            origin = c1.text_input(t("Travelling from"), placeholder="Delhi, Etawah, Pune...", max_chars=120,
                                   key="land_from")
            destination = c2.text_input(t("Where to?"), placeholder="Goa, Jaipur, Manali...", max_chars=120,
                                        key="land_to")
            start = c3.date_input(t("Check in"), value=date.today() + timedelta(days=30), min_value=date.today(),
                                  key="land_start")
            end = c4.date_input(t("Check out"), value=date.today() + timedelta(days=34), min_value=date.today(),
                                key="land_end")
            go = c5.form_submit_button(t("Plan trip"), type="primary", width="stretch")
if go:
    session.wizard.update({"origin": origin.strip(), "destination_name": destination.strip(),
                           "start_date": start, "end_date": max(end, start)})
    found = quick_plan.problems(origin, destination, start, end)
    if found:
        for message in found:
            ui.notice("warn", t("Almost there"), message)
    elif not quick_plan.india_gate(session, origin, destination):
        pass
    elif session.authed:
        quick_plan.create_and_start(session, origin=origin, destination=destination, start=start, end=max(end, start),
                                     adults=int(options["adults"]), currency=str(options["currency"]),
                                     preferences=quick_plan.preferences_from(options))
    else:
        session.flash("info", "Sign in to start planning. Your trip details are kept.")
        session.go("pages/auth.py")
        st.rerun()

st.write("")
if not session.authed and st.button(t("Create a free account"), key="landing_register"):
    session.go("pages/auth.py")
    st.rerun()

ui.section_title(t("Plan by theme"))
THEMES = ["Beaches", "Mountains", "Romantic", "Heritage", "Spiritual", "Nature"]
with st.container(key="themes"):
    for col, theme in zip(st.columns(len(THEMES)), THEMES, strict=True):
        if col.button(t(theme), key=f"theme_{theme}", width="stretch"):
            st.session_state["idea_theme"] = theme
ui.section_title(t("Trip ideas across India"))
ideas = shell.call(lambda c: c.destinations(), quiet=True) or []
if ideas:
    pick = st.session_state.get("idea_theme", "All")
    if pick != "All" and st.button(t("Showing {pick}. Show all", pick=t(pick)), key="idea_clear"):
        st.session_state["idea_theme"] = "All"
        st.rerun()
    shown = [d for d in ideas if pick == "All" or pick in d.categories]
    ideas_ui.render(shown, prefix="home", session=session)
    st.caption(t("Pictures come from Wikipedia and web image search; each opens its source on the page."))
else:
    ui.notice("info", t("Trip ideas are loading"), t("We could not load pictures just now. Try again in a moment."))

if ideas:
    ui.html(macro("stats_band", [(str(len(ideas)), t("Indian destinations to explore")),
                                  (t("5 things"), t("Flights, stay, places, itinerary, map")),
                                  (t("1 chat"), t("Plan a trip in one sentence"))]))
ui.section_title(t("How it works"))
ui.grid([
    macro("feature_card", "1", t("Describe your trip"),
          t("Dates, travellers, budget and what you enjoy. Skip anything you like.")),
    macro("feature_card", "2", t("Agents do the research"),
          t("Flights, hotels, weather and places are looked up in parallel. A reviewer checks the plan.")),
    macro("feature_card", "3", t("Review, adjust, go"),
          t("Open the itinerary, map and budget. You decide what to book; we never book for you.")),
])

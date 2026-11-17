"""Page 6: Destination explorer."""

from __future__ import annotations

import streamlit as st

from components import shell, ui
from components.plan_page import load_plan
from services import plan as P
from services.session import Session
from utils.presentation import badge_for
from utils.sanitize import md_escape, md_link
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

_names = [str(dest.get("destination") or "")] + [str(a) for a in (dest.get("attractions") or [])[:5]]
if not Session().preview and _names[0]:
    pictures = shell.call(lambda c: c.place_images(_names), quiet=True) or []
    if pictures:
        ui.section_title("Pictures")
        cols = st.columns(min(3, len(pictures)))
        for i, pic in enumerate(pictures):
            with cols[i % len(cols)]:
                st.image(pic.image_url, caption=pic.name, width="stretch")
                st.caption(f"{md_link('Wikipedia', pic.page_url)}: author and licence on the page")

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

ui.section_title("Local tips from the web")
ui.notice("info", "Found on the web, not verified",
          "These are search results with links to the original pages. They are not reviews and TravelMate "
          "has not checked them.")
place = str(dest.get("destination") or "").strip()
if Session().preview:
    st.info("Local tips are available on your own planned trips.")
elif place and st.button("Find local tips", key="local_tips"):
    result = shell.call(lambda c: c.local_research(place))
    if result is not None:
        for topic in result.topics:
            st.markdown(f"**{md_escape(topic.topic)}**")
            for hit in topic.hits:
                host = hit.url.split("/")[2] if hit.url.count("/") >= 2 else hit.url
                st.markdown(f"- {md_link(hit.title, hit.url)} · {md_escape(host)} · "
                            f"_via {md_escape(hit.provider)}_")
                if hit.snippet:
                    st.caption(md_escape(hit.snippet[:240]))
        if result.note:
            st.caption(md_escape(result.note))

"""Community: real experiences posted by TravelMate users, plus tips found on the web for a destination."""

from __future__ import annotations

import streamlit as st

from components import shell, ui
from services.session import Session

session = Session()
ui.page_title("Community", "Experiences from travellers who used TravelMate.")
ui.notice("info", "Written by people, not by the AI",
          "These are posts by TravelMate users. They are not verified and TravelMate does not edit them.")

destination = st.text_input("Destination", value=st.session_state.get("community_dest", ""), max_chars=120,
                            placeholder="For example: Goa, India", key="community_dest")

if destination.strip():
    rows = shell.call(lambda c: c.list_experiences(destination.strip())) or []
    ui.section_title(f"Experiences in {destination.strip()[:60]}")
    if not rows:
        st.info("No one has posted about this place yet. Be the first below.")
    for row in rows:
        with st.container(border=True):
            st.text(f"{row.title}  ({'*' * row.rating}{'-' * (5 - row.rating)})")
            st.text(row.body)                           # plain text: user content is never rendered as markup
            when = f" · visited {row.visited_on}" if row.visited_on else ""
            st.caption(f"By {row.author}{when}")
            if row.mine and st.button("Delete my post", key=f"del_{row.id}"):
                shell.call(lambda c, i=row.id: c.delete_experience(i))
                st.rerun()

ui.section_title("Share your past experience")
if not session.authed:
    st.info("Sign in to post your own experience.")
else:
    with st.form("experience_form", clear_on_submit=True):
        dest = st.text_input("Where did you go?", max_chars=120, value=destination)
        title = st.text_input("Title", max_chars=120)
        body = st.text_area("What was it like? (at least 20 characters)", max_chars=2000, height=160)
        cols = st.columns(2)
        rating = cols[0].slider("Rating", 1, 5, 4)
        visited = cols[1].text_input("When (YYYY-MM, optional)", max_chars=7, placeholder="2026-02")
        if st.form_submit_button("Post experience", type="primary"):
            fields = {"destination": dest.strip(), "title": title.strip(), "body": body.strip(), "rating": rating,
                      "visited_on": visited.strip() or None}
            if shell.call(lambda c: c.post_experience(fields)) is not None:
                ui.notice("ok", "Thanks, your experience is posted", "Other travellers can now see it.")
    mine = shell.call(lambda c: c.my_experiences(), quiet=True) or []
    if mine:
        ui.section_title("Your posts")
        for row in mine:
            st.text(f"{row.destination}: {row.title}")

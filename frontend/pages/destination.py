"""Destination story page: a large picture, a short guide, highlights with pictures, and a Build-a-trip button."""

from __future__ import annotations

import streamlit as st

from components import pictures, shell, ui
from services.session import Session
from utils.sanitize import md_link
from utils.templates import macro

session = Session()
slug = session.destination_slug
ideas = shell.call(lambda c: c.destinations(), quiet=True) or []
dest = next((d for d in ideas if d.slug == slug), None)
if dest is None:
    ui.page_title("Destination", "Choose a destination from the home page.")
    if st.button("Back to trip ideas", key="dest_back_empty"):
        session.go("pages/dashboard.py" if session.authed else "pages/landing.py")
        st.rerun()
    st.stop()

pictures.hero(dest.name, dest.state)

left, right = st.columns([2, 1])
with left:
    ui.section_title(dest.tagline)
    st.write(dest.blurb)
    ui.html(macro("chips", dest.categories))
with right:
    ui.html(macro("info_card", "Best time to go", [dest.best_time], True))
    if st.button(f"Build a trip to {dest.name}", type="primary", key="dest_build", width="stretch"):
        session.wizard["destination_name"] = dest.start_from
        session.go("pages/create_trip.py" if session.authed else "pages/auth.py")
        st.rerun()

ui.section_title("Highlights")
shots = shell.call(lambda c: c.destination_pictures(dest.slug), quiet=True) or []
by_name = {p.name.lower(): p for p in shots}
images = {name: by_name.get(name.lower()) for name in dest.highlights}


def highlights(poll: bool) -> None:
    """Highlight cards; the photos download in the background, so redraw until they are all there."""
    uris, pending = pictures.card_photos(images)
    if poll and not pending:
        st.rerun()
    cols = st.columns(3)
    for i, name in enumerate(dest.highlights):
        with cols[i % 3]:
            pic = images[name]
            if pic is not None and uris.get(name):
                st.image(uris[name], width="stretch")
                st.caption(f"{pic.credit}. {md_link('Source', pic.page_url)}")
            st.markdown(f"**{name}**")


_, waiting = pictures.card_photos(images)
st.fragment(run_every=1.0 if waiting else None)(highlights)(waiting)

if st.button("Back to all trip ideas", key="dest_back"):
    session.go("pages/dashboard.py" if session.authed else "pages/landing.py")
    st.rerun()

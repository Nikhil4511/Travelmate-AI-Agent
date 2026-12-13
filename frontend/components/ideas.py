"""Photo cards for trip ideas, shared by the home page and the dashboard. Photos arrive in the background."""

from __future__ import annotations

from collections.abc import Sequence

import streamlit as st

from components import pictures, ui
from services.api_client import Destination
from services.session import Session
from utils.i18n import t
from utils.templates import macro


def render(ideas: Sequence[Destination], *, prefix: str, session: Session, columns: int = 3) -> None:
    """Cards with Read more and Build a trip buttons; redraws itself until every photo has been downloaded."""
    images = {d.slug: d.image for d in ideas}

    def grid(poll: bool) -> None:
        uris, pending = pictures.card_photos(images)
        if poll and not pending:
            st.rerun()
        for start in range(0, len(ideas), columns):
            for col, d in zip(st.columns(columns), ideas[start:start + columns], strict=False):
                with col:
                    ui.html(macro("idea_card", d.name, d.state, d.tagline, d.categories, uris.get(d.slug, ""), ""))
                    more, build = st.columns(2)
                    if more.button(t("Read more"), key=f"{prefix}_more_{d.slug}", width="stretch"):
                        session.destination_slug = d.slug
                        session.go("pages/destination.py")
                        st.rerun()
                    if build.button(t("Build a trip"), key=f"{prefix}_build_{d.slug}", type="primary", width="stretch"):
                        session.wizard["destination_name"] = d.start_from
                        session.go("pages/create_trip.py" if session.authed else "pages/auth.py")
                        st.rerun()

    _, waiting = pictures.card_photos(images)
    st.fragment(run_every=1.0 if waiting else None)(grid)(waiting)

"""Shared opening for every page that shows a trip plan."""

from __future__ import annotations

from typing import Any

import streamlit as st

from components import shell, ui
from services.plan_source import SAMPLE_NOTICE, PlanUnavailable, get_plan_source
from services.session import Session


def load_plan() -> dict[str, Any] | None:
    """The plan to show, or None after rendering a clear message (the page must then stop)."""
    session = Session()
    if not shell.need_plan_access():
        return None
    source = get_plan_source(session.preview, lambda trip_id: shell.call(lambda c: c.trip_plan(trip_id)))
    try:
        plan = source.plan_for(session.trip_id or "")
    except PlanUnavailable as exc:
        ui.notice("info", "Plan not available yet", str(exc))
        cols = st.columns(2)
        if session.trip_id and cols[0].button("Go to planning", type="primary", key="plan_go"):
            session.go("pages/workspace.py")
            st.rerun()
        if session.authed and cols[1].button("Open the sample trip", key="plan_sample"):
            session.preview = True
            session.trip_id = None
            session.go("pages/itinerary.py")
            st.rerun()
        return None
    if source.is_sample:
        ui.notice("demo", "Sample trip", SAMPLE_NOTICE)
    return plan

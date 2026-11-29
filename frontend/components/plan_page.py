"""Shared opening for every page that shows a trip plan."""

from __future__ import annotations

from typing import Any

import streamlit as st

from components import shell, ui
from services.plan_source import PlanUnavailable, get_plan_source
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
        if session.trip_id and st.button("Go to planning", type="primary", key="plan_go"):
            session.go("pages/workspace.py")
            st.rerun()
        return None
    return plan

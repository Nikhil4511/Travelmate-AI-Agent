"""Page 14: Admin (the backend enforces the admin role on every call; this page only reflects it)."""

from __future__ import annotations

import streamlit as st

from components import shell, ui
from services.session import Session
from utils.templates import macro

session = Session()
if not session.is_admin:
    ui.notice("error", "Admins only", "You do not have access to this page.")
    st.stop()

ui.page_title("Admin", "Platform overview.")
stats = shell.call(lambda c: c.admin_stats())
if stats:
    ui.kpis([("Users", str(stats.get("users", 0)), "registered accounts"),
             ("Trips", str(stats.get("trips", 0)), "saved by all users")])

ui.section_title("Not collected yet")
ui.grid([macro("info_card", title, ["Needs the planning-run API, which is connected in the next release."])
         for title in ("Failed planning runs", "Token usage and cost", "User feedback")])

ui.section_title("Platform health")
ready = shell.call(lambda c: c.ready(), quiet=True)
if ready is None:
    ui.notice("error", "Health unavailable", "The health endpoint could not be read.")
else:
    rows = [{"name": name, "meta": f"{comp.latency_ms:.0f} ms", "kind": "ok" if comp.ok else "down",
             "label": "Online" if comp.ok else "Offline"} for name, comp in ready.components.items()]
    headline = "All systems operational" if ready.status == "ready" else "Degraded"
    ui.html(macro("status_panel", "Services", headline, rows))

"""Page 10: Budget."""

from __future__ import annotations

import plotly.graph_objects as go
import streamlit as st

from components import ui
from components.plan_page import load_plan
from services import plan as P
from utils.presentation import price_display, to_decimal
from utils.sanitize import md_escape, md_link

plan = load_plan()
if plan is None:
    st.stop()

budget = P.section(plan, "budget")
ui.page_title("Budget", "Where the money goes.")
if not budget:
    ui.notice("info", "No budget", "This plan has no budget.")
    st.stop()

cur = str(budget.get("currency"))
demo = bool(budget.get("contains_demo_data"))
if demo:
    ui.notice("demo", "Includes sample prices",
              "Flight and hotel amounts are sample data. The total is not a real quote.")
if not budget.get("complete", True):
    ui.notice("warn", "Incomplete", f"Not converted: {', '.join(budget.get("unconverted", []))}")

total = price_display(budget.get("total"), cur, "demo" if demo else "estimated")
ui.kpis([("Estimated total", total.text if not demo else f"{budget.get('total')} {cur} (incl. samples)",
          "estimate"), ("Your budget", f"{budget.get('budget')} {cur}", "limit you set"),
         ("Remaining", f"{budget.get('remaining')} {cur}", "over budget" if budget.get("over_budget") else "left")])

lines = P.budget_lines(plan)
real = [ln for ln in lines if ln["provenance"] != "demo" and to_decimal(ln.get("amount")) is not None]
if real:
    fig = go.Figure(go.Pie(labels=[ln["label"] for ln in real], values=[float(to_decimal(ln["amount"])) for ln in real],
                           hole=0.5))
    fig.update_layout(title="Estimated lines (sample prices excluded)", margin={"t": 40, "b": 0, "l": 0, "r": 0})
    st.plotly_chart(fig, width="stretch")
for ln in lines:
    st.markdown(f"**{md_escape(str(ln['label']))}** · {ln['display'].text} · _{ln['display'].badge.label}_  \n"
                f"{md_escape(str(ln.get('basis', '')))}")
    links = [u for u in ln.get("sources", []) if isinstance(u, str) and u.startswith(("https://", "http://"))]
    if links:
        shown = ", ".join(md_link(u.split("/")[2], u) for u in links[:4])
        st.caption(f"Researched from: {shown}")
for note in budget.get("notes", []):
    st.caption(md_escape(str(note)))

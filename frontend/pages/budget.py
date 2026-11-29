"""Page 10: Budget."""

from __future__ import annotations

import plotly.graph_objects as go
import streamlit as st

from components import ui
from components.plan_page import load_plan
from services import plan as P
from utils.presentation import to_decimal
from utils.sanitize import md_escape
from utils.templates import macro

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

req = plan.get("request") or {}
people = int(req.get("travelers") or 1)
start, end = P.parse_day(req.get("start_date")), P.parse_day(req.get("end_date"))
days = ((end - start).days + 1) if start and end else None
symbol = {"INR": "\u20b9", "USD": "$", "EUR": "\u20ac", "GBP": "\u00a3"}.get(cur, "")
number = to_decimal(budget.get("total"))
total_text = (f"{symbol}{number:,.0f}" if symbol else f"{number:,.0f} {cur}") if number is not None else "Not available"
limit = to_decimal(budget.get("budget"))
pct = min(100, int(number / limit * 100)) if (limit and number is not None and limit > 0) else 0
chip = "Over your budget" if budget.get("over_budget") else ("Within your budget" if limit else "No budget set")
budget_text = (f"Your budget {symbol}{limit:,.0f}" + (f" - {symbol}{to_decimal(budget.get('remaining')) or 0:,.0f} left"
               if not budget.get("over_budget") else "")) if limit else ""
who = f"Budget for {people} traveller{'s' if people != 1 else ''}"
flight = P.flight_summary(plan) or {}
parts = (f"{days} days" if days else "", flight.get("trip", ""), flight.get("cabin", ""))
caption = " · ".join(x for x in parts if x)
if number is not None and people > 1:
    caption += f"{' · ' if caption else ''}about {symbol}{number / people:,.0f} per person" if symbol else \
        f"{' · ' if caption else ''}about {number / people:,.0f} {cur} per person"
ui.html(macro("cost_summary", total_text + (" (incl. samples)" if demo else ""), caption, chip, pct, budget_text, who))

with st.expander("How to read this page", expanded=False):
    st.markdown("- **Live price**: a real price found today for your trip.\n"
                "- **Estimate**: a typical price taken from several web pages. It is not a quote.\n"
                f"- Every amount is the total for all {people} traveller{'s' if people != 1 else ''}, not per person.\n"
                "- Flight and hotel prices can change by the time you book.")

lines = P.budget_lines(plan)
ui.section_title("Where the money goes")
cards = []
for ln in lines:
    title, icon, sub = P.category_title(str(ln.get("category") or ""), str(ln["label"]))
    badge = ln["display"].badge
    kind = {"live": "live", "estimate": "estimate", "demo": "demo"}.get(badge.kind, "live")
    links = [u for u in ln.get("sources", []) if isinstance(u, str) and u.startswith(("https://", "http://"))]
    label = {"live": "Live price", "cached": "Live price", "estimate": "Estimate"}.get(badge.kind, badge.label)
    cards.append(macro("cost_card", title, sub, icon, ln["display"].text.replace("≈ ", "").replace(" (estimate)", ""),
                       label, kind, ln["plain"], ", ".join(u.split("/")[2] for u in links[:3])))
st.html("".join(cards))

SKY = ["#7dd3fc", "#bae6fd", "#38bdf8", "#a5f3fc", "#93c5fd", "#99f6e4", "#c7e9fb", "#67e8f9"]   # light sky blues
real = [ln for ln in lines if ln["provenance"] != "demo" and to_decimal(ln.get("amount")) is not None]
if real:
    fig = go.Figure(go.Pie(labels=[P.category_title(str(ln.get("category") or ""), str(ln["label"]))[0] for ln in real],
                           values=[float(to_decimal(ln["amount"])) for ln in real], hole=0.55,
                           marker={"colors": SKY, "line": {"color": "rgba(255,255,255,.9)", "width": 2}},
                           textfont={"color": "#0b3b5c"}))
    fig.update_layout(title="Share of the total", margin={"t": 40, "b": 0, "l": 0, "r": 0},
                      paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)")
    st.plotly_chart(fig, width="stretch")
for note in budget.get("notes", []):
    st.caption(md_escape(str(note)))

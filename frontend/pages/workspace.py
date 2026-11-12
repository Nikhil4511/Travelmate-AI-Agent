"""Page 5: Planning workspace (what the pipeline produced)."""

from __future__ import annotations

import streamlit as st

from components import ui
from components.plan_page import load_plan
from services import plan as P
from utils.templates import macro

plan = load_plan()
if plan is None:
    st.stop()

req = plan.get("request") or {}
ui.page_title(f"Planning workspace: {req.get('destination_name', 'your trip')}", str(plan.get("summary", "")))
ui.section_title("What was prepared")
ui.html(macro("agent_board", P.agent_board(plan)))

ui.section_title("Where the data came from")
for src in P.source_badges(plan):
    st.markdown(f"**{src['area']}** · {src['provider']} · {src['label']}"
                + (f" · _{src['attribution']}_" if src["attribution"] else ""))

review = P.section(plan, "review") or {}
ui.section_title("Review")
st.markdown(f"Verdict: **{review.get('verdict', 'n/a')}**")
for issue in review.get("issues", []):
    ui.notice("warn" if issue.get("severity") != "error" else "down", str(issue.get("code")), str(issue.get("message")))
if plan.get("warnings"):
    with st.expander("All notes and warnings"):
        for w in plan["warnings"]:
            st.markdown(f"- {w}")
ui.section_title("Next steps")
for step in plan.get("next_steps", []):
    st.markdown(f"- {step}")

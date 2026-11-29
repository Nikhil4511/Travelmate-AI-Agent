"""Page 5: Planning workspace. Starts a planning run, follows it, asks the traveller's questions, shows the result."""

from __future__ import annotations

import streamlit as st

from components import pdf_button, pictures, shell, ui
from components.plan_page import load_plan
from components.trip_map import render_trip_map
from services import plan as P
from services.api_client import Run
from services.session import Session
from utils.sanitize import md_escape
from utils.templates import macro

POLL_SECONDS = 3
session = Session()



@st.fragment(run_every=POLL_SECONDS)
def follow(run_id: str) -> None:
    """Poll the run; when it leaves queued/running, rerun the whole page so it shows the outcome."""
    run = shell.call(lambda c: c.get_run(run_id), quiet=True)
    if run is None:
        st.caption("Could not check progress just now. Retrying...")
        return
    if not run.active:
        st.rerun()
    label = "Waiting for a worker" if run.status == "queued" else "Agents are researching and drafting"
    st.markdown(f"**{label}...** This usually takes about a minute. You can leave this page open.")
    st.progress(0.15 if run.status == "queued" else 0.6)


def start_button(label: str) -> None:
    if st.button(label, type="primary", key="start_run"):
        st.session_state.pop(f"pdf_{session.trip_id}", None)        # a new plan needs a new PDF
        run = shell.call(lambda c: c.start_run(session.trip_id or ""))
        if run is not None:
            st.rerun()


def questions_form(run: Run) -> None:
    ui.notice("info", "A few quick questions", "The planner needs a bit more information to continue.")
    with st.form("answer_form"):
        for n, question in enumerate(run.questions):
            st.text_area(question, key=f"ans_{n}", max_chars=500)
        if st.form_submit_button("Continue planning", type="primary"):
            answers = [f"{q} {st.session_state.get(f'ans_{n}', '').strip()}" for n, q in enumerate(run.questions)]
            if not any(st.session_state.get(f"ans_{n}", "").strip() for n in range(len(run.questions))):
                ui.notice("warn", "Answer needed", "Please answer at least one question.")
            elif shell.call(lambda c: c.answer_run(run.id, "\n".join(answers))) is not None:
                st.rerun()


def real_trip_controls() -> Run | None:
    """Returns the latest run (or None). Renders whatever the run state needs."""
    if not session.trip_id:
        ui.page_title("Planning workspace", "Choose a trip first.")
        ui.notice("info", "No trip selected", "Open one of your trips from Saved trips or the dashboard.")
        st.stop()
    trip = shell.call(lambda c: c.get_trip(session.trip_id or ""))
    if trip is None:
        st.stop()
    ui.page_title(f"Planning: {trip.title}", f"{trip.destination_name}, {trip.start_date:%d %b %Y} to "
                  f"{trip.end_date:%d %b %Y}")
    pictures.hero(trip.destination_name, "Your trip")
    run = shell.call(lambda c: c.latest_run(trip.id))
    if run is None:
        ui.notice("info", "Not planned yet", "Start planning and the agents will research flights, hotels, "
                  "weather and places, then draft your itinerary.")
        start_button("Plan this trip")
        st.stop()
    if run.active:
        follow(run.id)
        st.stop()
    if run.status == "awaiting_input":
        questions_form(run)
        st.stop()
    if run.status == "failed":
        ui.notice("error", "Planning did not finish", run.reason or "Something went wrong.")
        for q in run.questions:
            st.markdown(f"- {md_escape(q)}")
        start_button("Try again")
        st.stop()
    return run


run = real_trip_controls()
plan = load_plan()
if plan is None:
    st.stop()

req = plan.get("request") or {}
if run is not None:
    _again, _pdf, _ = st.columns([1, 1, 2])
    with _again:
        start_button("Plan again")
    with _pdf:
        pdf_button.render(session.trip_id or "", f"{req.get('origin') or 'trip'} to {req.get('destination') or ''}",
                          key="ws_pdf", plan=plan)
else:
    ui.page_title(f"Planning workspace: {req.get('destination', 'your trip')}", str(plan.get("summary", "")))
ui.section_title("Day by day")
_days = P.itinerary_days(plan)
if _days:
    for _d in _days:
        _titles = [str(a.get("title", "")) for a in _d["activities"]][:6]
        st.text(f"Day {_d['number']}: " + "; ".join(t for t in _titles if t))
    st.caption("Open the Itinerary page from the menu for the full day plan with times.")
else:
    ui.notice("info", "No itinerary yet", "Press Plan again once the review notes below are fixed.")
render_trip_map(plan, key="workspace", height=380)

ui.section_title("What was prepared")
ui.html(macro("agent_board", P.agent_board(plan)))

review = P.section(plan, "review") or {}
summary = P.review_summary(review, plan)
ui.section_title("Review verdict")
ui.notice({"approve": "ok", "revise": "warn", "blocked": "error"}.get(summary["verdict"], "info"),
          summary["headline"], summary["explanation"])
for item in summary["items"]:
    ui.html(macro("review_card", {"error": "error", "warning": "warn"}.get(item["severity"], "info"), item["meaning"],
                  item["detail"], item["fix"]))
if summary["checks"]:
    st.caption("Checks run: " + ", ".join(md_escape(c) for c in summary["checks"]))
if plan.get("warnings"):
    with st.expander("All notes and warnings"):
        for w in plan["warnings"]:
            st.markdown(f"- {md_escape(str(w))}")
ui.section_title("Next steps")
for step in plan.get("next_steps", []):
    st.markdown(f"- {md_escape(str(step))}")

ui.sources(P.source_lines(plan))

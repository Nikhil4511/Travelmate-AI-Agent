"""Page 4: Create trip wizard (4 steps, optional steps can be skipped)."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

import streamlit as st

from components import quick_plan, shell, ui
from services.api_client import ApiError, Trip
from services.session import Session

STEPS = ["Where and when", "Travellers and budget", "Preferences", "Review"]
INTERESTS = ["Food", "History", "Nature", "Art", "Nightlife", "Shopping", "Beaches", "Adventure", "Relaxation"]
CABINS = {
    "economy": "Economy", "premium_economy": "Premium economy", "business": "Business class", "first": "First class",
}
STAYS = ["No preference", "Budget", "Mid-range", "Luxury"]
MAX_DAYS = 90

session = Session()
draft = session.wizard
step = int(draft.get("_step", 0))
ui.page_title("Plan a new trip", "Just tell us where from, where to and when. The rest is optional.")
ui.stepper(STEPS, step)


def go_to(new_step: int) -> None:
    draft["_step"] = new_step
    st.rerun()


def errors_for_dates() -> list[str]:
    start, end = draft.get("start_date"), draft.get("end_date")
    found = []
    if not draft.get("destination_name", "").strip():
        found.append("Enter a destination.")
    if not (start and end):
        found.append("Choose your dates.")
    elif end < start:
        found.append("The end date cannot be before the start date.")
    elif (end - start).days + 1 > MAX_DAYS:
        found.append(f"A trip can span at most {MAX_DAYS} days.")
    return found


if step == 0:
    with st.form("wiz0"):
        draft["destination_name"] = st.text_input("Destination", value=draft.get("destination_name", ""),
                                                  placeholder="Goa, Jaipur, Manali...", max_chars=200)
        draft["origin"] = st.text_input("Travelling from", value=draft.get("origin", ""), max_chars=200,
                                        placeholder="Delhi, Etawah, Pune...")
        default_start = draft.get("start_date") or date.today() + timedelta(days=30)
        c1, c2 = st.columns(2)
        draft["start_date"] = c1.date_input("Start date", value=default_start, min_value=date.today())
        draft["end_date"] = c2.date_input("End date", value=draft.get("end_date") or default_start + timedelta(days=4),
                                          min_value=date.today())
        draft["title"] = st.text_input("Trip name (optional)", value=draft.get("title", ""), max_chars=200)
        quick = st.form_submit_button("Plan my whole trip", type="primary")
        nxt = st.form_submit_button("Customise first")
    if quick and not (draft.get("start_date") and draft.get("end_date")):
        quick = False
    if quick:
        found = quick_plan.problems(draft.get("origin", ""), draft.get("destination_name", ""),
                                    draft.get("start_date"), draft.get("end_date"))
        for p in found:
            ui.notice("error", "Check this", p)
        if not found and quick_plan.india_gate(session, draft["origin"], draft["destination_name"]):
            quick_plan.create_and_start(session, origin=draft["origin"], destination=draft["destination_name"],
                                        start=draft["start_date"], end=draft["end_date"])
    if nxt:
        problems = errors_for_dates()
        for p in problems:
            ui.notice("error", "Check this", p)
        if not problems and quick_plan.india_gate(session, draft.get("origin", ""), draft["destination_name"]):
            go_to(1)

elif step == 1:
    with st.form("wiz1"):
        c1, c2 = st.columns(2)
        draft["adults"] = c1.number_input("Adults", 1, 20, int(draft.get("adults", 2)))
        draft["children"] = c2.number_input("Children", 0, 20, int(draft.get("children", 0)))
        c3, c4 = st.columns([2, 1])
        budget_text = c3.text_input("Total budget for all travellers (optional)", value=draft.get("budget_text", ""),
                                    placeholder="e.g. 50000")
        codes = list(quick_plan.CURRENCIES)
        now = draft.get("currency", "INR")
        draft["currency"] = c4.selectbox("Currency", codes, format_func=quick_plan.CURRENCIES.get,
                                         index=codes.index(now) if now in codes else 0)
        back, nxt = st.columns(2)
        went_back = back.form_submit_button("Back")
        went_next = nxt.form_submit_button("Continue", type="primary")
    draft["budget_text"] = budget_text
    if went_back:
        go_to(0)
    if went_next:
        try:
            amount = Decimal(budget_text.strip().replace(",", "")) if budget_text.strip() else None
            if amount is not None and not 0 <= amount <= Decimal(1_000_000_000):
                raise InvalidOperation
        except InvalidOperation:
            ui.notice("error", "Check this", "Enter the budget as a plain number, for example 2500.")
        else:
            draft["budget_total"] = str(amount) if amount is not None else None
            go_to(2)

elif step == 2:
    with st.form("wiz2"):
        draft["interests"] = st.multiselect("What do you enjoy?", INTERESTS, default=draft.get("interests", []))
        draft["pace"] = st.select_slider("Pace", ["Relaxed", "Balanced", "Packed"],
                                         value=draft.get("pace", "Balanced"))
        draft["trip_type"] = st.radio("Flights", ["round_trip", "one_way"], horizontal=True,
                                      format_func=quick_plan.TRIP_TYPES.get,
                                      index=["round_trip", "one_way"].index(draft.get("trip_type", "round_trip")))
        draft["travel_class"] = st.selectbox("Flight class", list(CABINS), format_func=CABINS.get,
                                             index=list(CABINS).index(draft.get("travel_class", "economy")))
        draft["stay"] = st.selectbox("Where would you like to stay?", STAYS,
                                     index=STAYS.index(draft.get("stay", STAYS[0])))
        draft["notes"] = st.text_area("Anything else we should know? (optional)", value=draft.get("notes", ""),
                                      max_chars=500)
        back, skip, nxt = st.columns(3)
        went_back = back.form_submit_button("Back")
        skipped = skip.form_submit_button("Skip")
        went_next = nxt.form_submit_button("Continue", type="primary")
    if went_back:
        go_to(1)
    if skipped:
        for key in ("interests", "pace", "stay", "notes", "travel_class", "trip_type"):
            draft.pop(key, None)
        go_to(3)
    if went_next:
        go_to(3)

else:
    start, end = draft.get("start_date"), draft.get("end_date")
    prefs = {k: draft[k] for k in ("interests", "pace", "stay", "notes", "travel_class", "trip_type")
             if draft.get(k) and not (k == "trip_type" and draft[k] == "round_trip")}
    ui.grid([
        ui.card("info_card", draft.get("title") or f"Trip to {draft.get('destination_name', '')}", [
            f"{draft.get('origin') or 'Origin not set'} to {draft.get('destination_name', '')}",
            f"{start:%d %b %Y} to {end:%d %b %Y}" if start and end else ""], True),
        ui.card("info_card", "Travellers and budget", [
            f"{draft.get('adults', 1)} adult(s), {draft.get('children', 0)} child(ren)",
            (f"Budget: {draft['budget_total']} {draft['currency']} for all travellers"
             if draft.get("budget_total") else "No budget set")]),
        ui.card("info_card", "Preferences", [", ".join(prefs.get("interests", [])) or "None chosen",
                                             f"Pace: {prefs.get('pace', 'not set')}",
                                             "Flights: " + quick_plan.TRIP_TYPES[prefs.get("trip_type", "round_trip")]
                                             + ", " + CABINS[prefs.get("travel_class", "economy")]]),
    ])
    back, save = st.columns(2)
    if back.button("Back", key="wiz3_back"):
        go_to(2)
    if save.button("Save trip", type="primary", key="wiz3_save"):
        fields = {
            "title": (draft.get("title") or f"Trip to {draft['destination_name']}").strip(),
            "destination_name": draft["destination_name"].strip(),
            "origin": (draft.get("origin") or "").strip() or None,
            "start_date": start.isoformat(), "end_date": end.isoformat(),
            "adults": int(draft.get("adults", 1)), "children": int(draft.get("children", 0)),
            "budget_total": draft.get("budget_total"), "currency": draft.get("currency", "INR"), "preferences": prefs,
        }
        try:
            with shell.api() as client:
                trip: Trip = client.create_trip(fields)
        except ApiError as exc:
            ui.notice("error", "Could not save the trip", exc.message)
            for name, msg in exc.fields.items():
                st.caption(f"{name.replace('_', ' ').capitalize()}: {msg}")
        except Exception:  # noqa: BLE001
            ui.notice("error", "Service unavailable", "We could not reach TravelMate. Please try again shortly.")
        else:
            session.clear_wizard()
            session.trip_id = trip.id
            session.flash("ok", f"Saved “{trip.title}”.")
            session.go("pages/workspace.py")
            st.rerun()

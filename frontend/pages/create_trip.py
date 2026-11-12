"""Page 4: Create trip wizard (4 steps, optional steps can be skipped)."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

import streamlit as st

from components import shell, ui
from services.api_client import ApiError, Trip
from services.session import Session

STEPS = ["Where and when", "Travellers and budget", "Preferences", "Review"]
CURRENCIES = ["USD", "EUR", "GBP", "INR", "JPY", "AUD", "CAD", "CHF", "SGD"]
INTERESTS = ["Food", "History", "Nature", "Art", "Nightlife", "Shopping", "Beaches", "Adventure", "Relaxation"]
STAYS = ["No preference", "Budget", "Mid-range", "Luxury"]
MAX_DAYS = 90

session = Session()
draft = session.wizard
step = int(draft.get("_step", 0))
ui.page_title("Plan a new trip", "Four short steps. You can skip the optional ones.")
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
                                                  placeholder="Lisbon, Portugal", max_chars=200)
        draft["origin"] = st.text_input("Travelling from (optional)", value=draft.get("origin", ""), max_chars=200)
        default_start = draft.get("start_date") or date.today() + timedelta(days=30)
        c1, c2 = st.columns(2)
        draft["start_date"] = c1.date_input("Start date", value=default_start, min_value=date.today())
        draft["end_date"] = c2.date_input("End date", value=draft.get("end_date") or default_start + timedelta(days=4),
                                          min_value=date.today())
        draft["title"] = st.text_input("Trip name (optional)", value=draft.get("title", ""), max_chars=200)
        nxt = st.form_submit_button("Continue", type="primary")
    if nxt:
        problems = errors_for_dates()
        for p in problems:
            ui.notice("error", "Check this", p)
        if not problems:
            go_to(1)

elif step == 1:
    with st.form("wiz1"):
        c1, c2 = st.columns(2)
        draft["adults"] = c1.number_input("Adults", 1, 20, int(draft.get("adults", 2)))
        draft["children"] = c2.number_input("Children", 0, 20, int(draft.get("children", 0)))
        c3, c4 = st.columns([2, 1])
        budget_text = c3.text_input("Total budget (optional)", value=draft.get("budget_text", ""), placeholder="2500")
        currency = draft.get("currency", "USD")
        position = CURRENCIES.index(currency) if currency in CURRENCIES else 0
        draft["currency"] = c4.selectbox("Currency", CURRENCIES, index=position)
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
        for key in ("interests", "pace", "stay", "notes"):
            draft.pop(key, None)
        go_to(3)
    if went_next:
        go_to(3)

else:
    start, end = draft.get("start_date"), draft.get("end_date")
    prefs = {k: draft[k] for k in ("interests", "pace", "stay", "notes") if draft.get(k)}
    ui.grid([
        ui.card("info_card", draft.get("title") or f"Trip to {draft.get('destination_name', '')}", [
            f"{draft.get('origin') or 'Origin not set'} to {draft.get('destination_name', '')}",
            f"{start:%d %b %Y} to {end:%d %b %Y}" if start and end else ""], True),
        ui.card("info_card", "Travellers and budget", [
            f"{draft.get('adults', 1)} adult(s), {draft.get('children', 0)} child(ren)",
            f"Budget: {draft['budget_total']} {draft['currency']}" if draft.get("budget_total") else "No budget set"]),
        ui.card("info_card", "Preferences", [", ".join(prefs.get("interests", [])) or "None chosen",
                                             f"Pace: {prefs.get('pace', 'not set')}"]),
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
            "budget_total": draft.get("budget_total"), "currency": draft.get("currency", "USD"), "preferences": prefs,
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

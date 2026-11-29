"""One-step planning: only where from, where to and the dates are needed. Everything else has a sensible default and
the airports, hotel search, itinerary and map are worked out by the planner itself."""

from __future__ import annotations

from datetime import date

import streamlit as st

from components import pictures, shell, ui
from services.api_client import ApiError
from services.session import Session

DEFAULT_CURRENCY = "INR"
CURRENCIES = {
    "INR": "INR - Indian rupee", "USD": "USD - US dollar", "EUR": "EUR - Euro",
    "NPR": "NPR - Nepalese rupee", "BDT": "BDT - Bangladeshi taka",
    "LKR": "LKR - Sri Lankan rupee", "BTN": "BTN - Bhutanese ngultrum", "PKR": "PKR - Pakistani rupee",
    "MVR": "MVR - Maldivian rufiyaa",
}
CABINS = {
    "economy": "Economy", "premium_economy": "Premium economy", "business": "Business class", "first": "First class",
}
TRIP_TYPES = {"round_trip": "Round trip", "one_way": "One way"}


def options_row(prefix: str) -> dict[str, object]:
    """Flight and traveller choices shown above the quick form: trip type, class, travellers, currency."""
    c1, c2, c3, c4 = st.columns([1.3, 1.2, 0.9, 1.4])
    trip_type = c1.radio("Flight", list(TRIP_TYPES), format_func=TRIP_TYPES.get, horizontal=True, key=f"{prefix}_tt")
    cabin = c2.selectbox("Class", list(CABINS), format_func=CABINS.get, key=f"{prefix}_cabin")
    adults = int(c3.number_input("Travellers", 1, 9, 2, key=f"{prefix}_adults"))
    currency = c4.selectbox("Currency", list(CURRENCIES), format_func=CURRENCIES.get, key=f"{prefix}_cur")
    return {"trip_type": trip_type, "travel_class": cabin, "adults": adults, "currency": currency}


def preferences_from(options: dict[str, object]) -> dict[str, str]:
    prefs: dict[str, str] = {}
    if options.get("trip_type") == "one_way":
        prefs["trip_type"] = "one_way"
    if options.get("travel_class") not in (None, "economy"):
        prefs["travel_class"] = str(options["travel_class"])
    return prefs


def problems(origin: str, destination: str, start: date | None, end: date | None) -> list[str]:
    found = []
    if not destination.strip():
        found.append("Enter where you want to go.")
    if not origin.strip():
        found.append("Enter where you are travelling from, so flights can be found.")
    if not (start and end):
        found.append("Choose your dates.")
    elif end < start:
        found.append("The end date cannot be before the start date.")
    elif (end - start).days + 1 > 90:
        found.append("A trip can span at most 90 days.")
    return found


def india_gate(session: Session, origin: str, destination: str) -> bool:
    """True when both places are in India. Otherwise shows the India-only message with Indian places to try."""
    try:
        with shell.api() as client:
            verdict = client.india_check(destination, origin)
    except Exception:  # noqa: BLE001 - the backend repeats this check when the trip is saved
        return True
    if verdict.ok:
        return True
    ui.notice("warn", "India only", verdict.message)
    if verdict.suggestions:
        st.caption("You could plan one of these instead:")
        cols = st.columns(len(verdict.suggestions))
        for col, s in zip(cols, verdict.suggestions, strict=True):
            if col.button(s.name, key=f"alt_{s.name}", help=s.why, width="stretch"):
                session.wizard["destination_name"] = s.name
                st.rerun()
    return False


def create_and_start(session: Session, *, origin: str, destination: str, start: date, end: date, adults: int = 2,
                     children: int = 0, currency: str = DEFAULT_CURRENCY,
                     preferences: dict[str, str] | None = None) -> bool:
    """Save the trip, start planning and open the workspace. Returns False (after showing why) on failure."""
    fields = {"title": f"{origin.strip()} to {destination.strip()}", "destination_name": destination.strip(),
              "origin": origin.strip(), "start_date": start.isoformat(), "end_date": end.isoformat(),
              "adults": adults, "children": children, "budget_total": None, "currency": currency,
              "preferences": preferences or {}}
    try:
        with shell.api() as client:
            trip = client.create_trip(fields)
            client.start_run(trip.id)
    except ApiError as exc:
        ui.notice("error", "Could not start planning", exc.message)
        return False
    except Exception:  # noqa: BLE001
        ui.notice("error", "Service unavailable", "We could not reach TravelMate. Please try again shortly.")
        return False
    pictures.prefetch(destination.strip())
    session.clear_wizard()
    session.trip_id = trip.id
    session.flash("ok", "Planning started. Flights, a stay, the itinerary and the map are being prepared.")
    session.go("pages/workspace.py")
    st.rerun()
    return True

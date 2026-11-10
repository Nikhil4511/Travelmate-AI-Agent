"""Default choices among provider options. Plain, explainable rules; the user can override later."""

from __future__ import annotations

from app.schemas.agents import FlightReport, HotelReport
from app.schemas.travel import FlightOption, HotelOption


def pick_flight(report: FlightReport | None) -> FlightOption | None:
    """The cheapest option (the report is already sorted by price)."""
    return report.options[0] if report and report.options else None


def pick_hotel(report: HotelReport | None) -> HotelOption | None:
    """The cheapest hotel within the nightly limit if one exists, otherwise the cheapest overall."""
    if not report or not report.hotels:
        return None
    within = [h for h in report.hotels if h.within_limit]
    return (within or report.hotels)[0].option

from datetime import date

from app.schemas.agents import FlightReport
from app.schemas.provider import Provenance


def test_report_records_what_was_searched_and_old_plans_still_load() -> None:
    base = dict(provider="serpapi", provenance=Provenance.LIVE, disclaimer=None, options=[], highlights={}, airlines=[],
                price_min=None, price_max=None, booking_links=[], notes=[])
    old = FlightReport(**base)
    assert old.trip_type is None and old.travellers is None
    new = FlightReport(**base, trip_type="round_trip", travellers=2, depart_date=date(2026, 12, 26),
                       return_date=date(2026, 12, 30))
    assert FlightReport.model_validate(new.model_dump(mode="json")).trip_type == "round_trip"

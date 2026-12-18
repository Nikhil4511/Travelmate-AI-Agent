from datetime import date

from app.schemas.travel import FlightQuery
from app.services.flights.serpapi import CLASS_CODES, _cabin, parse_flights


def _payload(cls):
    seg = {"airline": "IndiGo", "flight_number": "6E 1", "departure_airport": {"time": "2026-12-26 07:00"},
           "arrival_airport": {"time": "2026-12-26 09:30"}, "duration": 150}
    if cls:
        seg["travel_class"] = cls
    return {"best_flights": [{"flights": [seg], "price": 9800, "total_duration": 150}]}


def test_cabin_comes_from_the_provider_and_class_codes_match_serpapi() -> None:
    q = FlightQuery(origin="DEL", destination="GOI", depart_date=date(2026, 12, 26), travel_class="business")
    assert parse_flights(_payload("Business"), q)[0]["cabin"] == "Business"
    assert parse_flights(_payload(None), q)[0]["cabin"] is None
    assert CLASS_CODES == {"economy": 1, "premium_economy": 2, "business": 3, "first": 4}


def test_mixed_cabins_report_the_lowest() -> None:
    assert _cabin([{"travel_class": "Business"}, {"travel_class": "Economy"}]) == "Economy"


def test_take_off_and_landing_airports_come_from_the_provider() -> None:
    q = FlightQuery(origin="DEL", destination="GOI", depart_date=date(2026, 12, 26))
    payload = _payload("Economy")
    seg = payload["best_flights"][0]["flights"][0]
    seg["departure_airport"].update(name="Indira Gandhi International Airport", id="DEL")
    seg["arrival_airport"].update(name="Dabolim Airport", id="GOI")
    row = parse_flights(payload, q)[0]
    assert (row["from_airport"], row["from_code"], row["to_airport"], row["to_code"]) == (
        "Indira Gandhi International Airport", "DEL", "Dabolim Airport", "GOI")
    assert parse_flights(_payload("Economy"), q)[0]["from_airport"] is None

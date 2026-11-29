from services import plan as P


def _plan(**report):
    base = {"options": [{"airline": "IndiGo", "flight_number": "6E 1", "departure_at": "2026-12-26T07:00:00",
                         "arrival_at": "2026-12-26T09:30:00", "duration_minutes": 150, "stops": 0, "price": "9800.00",
                         "currency": "INR", "provenance": "live"}], "highlights": {}}
    base.update(report)
    return {"request": {"origin": "Delhi", "destination": "Goa"}, "flights": {"status": "ok", "data": base}}


def test_summary_says_round_trip_and_travellers(monkeypatch) -> None:
    plan = _plan(trip_type="round_trip", travellers=2, depart_date="2026-12-26", return_date="2026-12-30")
    monkeypatch.setattr(P, "section", lambda _plan, name: plan["flights"]["data"])
    s = P.flight_summary(plan)
    assert s["route"] == "Delhi to Goa"
    assert s["trip"] == "Round trip" and s["travellers"] == "2 travellers"
    assert s["dates"] == "26 Dec to 30 Dec"
    rows = P.flight_rows(plan)
    assert rows[0].price_note == "round trip · 2 travellers"


def test_older_plans_without_the_fields_still_render(monkeypatch) -> None:
    plan = _plan()
    monkeypatch.setattr(P, "section", lambda _plan, name: plan["flights"]["data"])
    s = P.flight_summary(plan)
    assert s["trip"] == "" and s["travellers"] == ""
    assert "as quoted" in s["scope"]


def test_one_way_and_single_traveller(monkeypatch) -> None:
    plan = _plan(trip_type="one_way", travellers=1, depart_date="2026-12-26")
    monkeypatch.setattr(P, "section", lambda _plan, name: plan["flights"]["data"])
    s = P.flight_summary(plan)
    assert s["trip"] == "One way" and s["travellers"] == "1 traveller" and s["dates"] == "26 Dec"


def test_cabin_is_shown_on_summary_and_each_flight(monkeypatch) -> None:
    plan = _plan(trip_type="round_trip", travellers=2, travel_class="business")
    plan["flights"]["data"]["options"][0]["cabin"] = "Business"
    monkeypatch.setattr(P, "section", lambda _plan, name: plan["flights"]["data"])
    assert P.flight_summary(plan)["cabin"] == "Business class"
    assert P.flight_rows(plan)[0].cabin == "Business"


def test_take_off_and_landing_airports_are_shown(monkeypatch) -> None:
    plan = _plan(trip_type="one_way", travellers=1)
    opt = plan["flights"]["data"]["options"][0]
    opt.update(from_airport="Indira Gandhi International Airport", from_code="DEL",
               to_airport="Dabolim Airport", to_code="GOI")
    monkeypatch.setattr(P, "section", lambda _plan, name: plan["flights"]["data"])
    row = P.flight_rows(plan)[0]
    assert row.from_place == "Indira Gandhi International Airport (DEL)" and row.to_place == "Dabolim Airport (GOI)"
    s = P.flight_summary(plan)
    assert s["from_place"] == row.from_place and s["to_place"] == row.to_place
    assert P.airport_text(None, None) == "" and P.airport_text("Leh Airport", None) == "Leh Airport"

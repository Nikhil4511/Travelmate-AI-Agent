from datetime import date

import pytest

from app.services.assistant import Assistant, ParsedTrip, parse_request


@pytest.mark.parametrize("text,expected", [
    ("plan a trip kanpur to Goa", ParsedTrip("Kanpur", "Goa", 4)),
    ("Plan a trip from Delhi to Manali for 5 days", ParsedTrip("Delhi", "Manali", 5)),
    ("kanpur se goa trip plan kro", ParsedTrip("Kanpur", "Goa", 4)),
    ("please plan my trip from Etawah to Jaipur 3 days", ParsedTrip("Etawah", "Jaipur", 3)),
    ("I want to plan a trip to Goa", ParsedTrip(None, "Goa", 4)),
    ("Plan a trip from Pune to Udaipur.", ParsedTrip("Pune", "Udaipur", 4)),
])
def test_parse_planning_requests(text: str, expected: ParsedTrip) -> None:
    assert parse_request(text) == expected


@pytest.mark.parametrize("text", ["what is the best time to visit Goa", "hello", "how are you"])
def test_parse_ignores_other_messages(text: str) -> None:
    assert parse_request(text) is None


async def test_reply_creates_a_plan_for_indian_trip() -> None:
    r = await Assistant(None, None, None).reply("plan a trip kanpur to Goa", today=date(2026, 11, 25))
    assert r.plan == ParsedTrip("Kanpur", "Goa", 4) and r.start == date(2026, 12, 25)


async def test_reply_asks_for_origin() -> None:
    r = await Assistant(None, None, None).reply("plan a trip to Goa")
    assert r.plan is None and "travel from" in r.text


async def test_foreign_trip_is_refused_with_indian_suggestions() -> None:
    r = await Assistant(None, None, None).reply("plan a trip from Delhi to Paris")
    assert r.plan is None and r.text.startswith("I plan trips in India only.")
    assert r.suggestions[0].name == "Pondicherry"


async def test_foreign_question_is_refused() -> None:
    r = await Assistant(None, None, None).reply("best time to visit Switzerland?")
    assert r.text.startswith("I plan trips in India only.") and r.suggestions


async def test_general_question_without_llm_explains() -> None:
    r = await Assistant(None, None, None).reply("best time to visit Goa?")
    assert "plan a trip from Kanpur to Goa" in r.text


def test_cabin_class_is_understood_and_kept_out_of_the_place_names() -> None:
    from app.agents.coordinator import cabin_from_text

    parsed = parse_request("plan a trip from Kanpur to Goa in business class for 4 days")
    assert parsed and (parsed.origin, parsed.destination, parsed.days, parsed.cabin) == ("Kanpur", "Goa", 4, "business")
    assert parse_request("plan a trip from Kanpur to Goa").cabin == "economy"
    assert cabin_from_text("Cabin class: premium economy.") == "premium_economy"
    assert cabin_from_text("a business trip to Goa") == "economy"
    assert cabin_from_text("first class tickets") == "first"


def test_one_way_is_understood_and_kept_out_of_the_place_names() -> None:
    from app.agents.coordinator import currency_from_text, trip_type_from_text

    parsed = parse_request("plan a one way trip from Kanpur to Goa for 3 days")
    assert parsed and (parsed.origin, parsed.destination, parsed.days, parsed.trip_type) == ("Kanpur", "Goa", 3, "one_way")
    assert parse_request("plan a trip from Kanpur to Goa").trip_type == "round_trip"
    assert trip_type_from_text("Flight type: one way.") == "one_way" and trip_type_from_text("round trip") == "round_trip"
    assert currency_from_text("Show prices in NPR.") == "NPR" and currency_from_text("Show prices in XYZ.") is None


def test_dollar_and_euro_are_allowed_currencies() -> None:
    from app.agents.coordinator import currency_from_text

    assert currency_from_text("Show prices in USD.") == "USD" and currency_from_text("Show prices in EUR.") == "EUR"

from datetime import date, datetime
from decimal import Decimal

import pytest

from app.agents.budget import run_budget_agent
from app.agents.discovery import nearby_places, run_discovery_agent
from app.agents.flights import run_flight_agent
from app.agents.hotels import run_hotel_agent
from app.agents.weather import assess_day, run_weather_agent
from app.core.exceptions import ProviderTimeout
from app.schemas.agents import BudgetAssumptions, TravelRequest
from app.schemas.discovery import Place, PlaceCategory
from app.schemas.provider import Provenance, ProviderCapabilities, ProviderResult, ResultStatus
from app.schemas.travel import FlightOption, HotelOption
from app.schemas.weather import DailyWeather
from app.services.currency.base import StaticRatesConverter
from app.services.discovery.demo import DemoDiscoveryProvider
from app.services.flights.demo import DemoFlightProvider
from app.services.hotels.demo import DemoHotelProvider
from app.services.weather.demo import DemoWeatherProvider

REQ = TravelRequest(destination="Lisbon", origin="Delhi", start_date=date(2027, 3, 1), end_date=date(2027, 3, 4),
                    travelers=2, budget_total=Decimal("2000"), currency="EUR", interests=["food"])
NOW = datetime(2027, 3, 1, 8, 0)


def flight(no="F1", price="500.00", minutes=600, stops=1, currency="EUR", url=None, prov=Provenance.LIVE):
    return FlightOption(provider="p", provenance=prov, airline="A", flight_number=no, departure_at=NOW,
                        arrival_at=NOW, duration_minutes=minutes, stops=stops, price=Decimal(price),
                        currency=currency, booking_url=url)


def hotel(name="H1", price="100.00", rating=None, currency="EUR", url=None, prov=Provenance.LIVE):
    return HotelOption(provider="p", provenance=prov, name=name, price_per_night=Decimal(price), currency=currency,
                       rating=rating, booking_url=url)


class Fixed:
    """A provider that returns whatever result it was built with."""

    name = "fixed"
    capabilities = ProviderCapabilities()

    def __init__(self, result=None, error=None):
        self.result, self.error = result, error

    async def _go(self, _query):
        if self.error:
            raise self.error
        return self.result

    search = forecast = _go


def live(items, status=ResultStatus.OK, error=None):
    return ProviderResult(status=status, provider="p", provenance=Provenance.LIVE, items=items, error=error)


# ------------------------------------------------------------------ flights
async def test_flights_are_ranked_and_highlighted_from_provider_data_only():
    items = [flight("F1", "500", 600, 1), flight("F2", "300", 900, 2), flight("F3", "700", 400, 0, url="https://x/f3")]
    res = await run_flight_agent(Fixed(live(items)), REQ)
    r = res.data
    assert res.ok and [o.flight_number for o in r.options] == ["F2", "F1", "F3"]
    assert r.highlights == {"cheapest": "F2", "fastest": "F3", "fewest_stops": "F3"}
    assert (r.price_min, r.price_max) == (Decimal("300"), Decimal("700")) and r.booking_links == ["https://x/f3"]
    assert r.provenance is Provenance.LIVE and r.disclaimer is None and res.warnings == []


async def test_flight_agent_never_invents_booking_links_and_says_so():
    res = await run_flight_agent(Fixed(live([flight()])), REQ)
    assert res.data.booking_links == [] and any("no booking links" in n for n in res.data.notes)


async def test_demo_flights_stay_demo_and_surface_the_disclaimer():
    res = await run_flight_agent(DemoFlightProvider(), REQ)
    assert res.data.provenance is Provenance.DEMO and res.data.disclaimer and res.warnings == [res.data.disclaimer]
    assert all(o.provenance is Provenance.DEMO for o in res.data.options)


async def test_flight_agent_asks_instead_of_guessing_missing_inputs():
    res = await run_flight_agent(DemoFlightProvider(), REQ.model_copy(update={"origin": None, "start_date": None}))
    assert res.run.status.value == "needs_input" and "origin" in res.error and "departure date" in res.error


async def test_flight_provider_failures_become_failed_results():
    assert (await run_flight_agent(Fixed(error=ProviderTimeout()), REQ)).run.error_code == "provider_timeout"
    failed = await run_flight_agent(Fixed(live([], ResultStatus.FAILED, "upstream 500")), REQ)
    assert failed.run.status.value == "failed" and failed.data is None


async def test_flight_mixed_currencies_and_empty_results_are_reported_not_hidden():
    mixed = await run_flight_agent(Fixed(live([flight("A", "100"), flight("B", "90", currency="USD")])), REQ)
    assert mixed.data.price_min is None and any("different currencies" in n for n in mixed.data.notes)
    empty = await run_flight_agent(Fixed(live([])), REQ)
    assert empty.ok and empty.data.highlights == {} and any("no flight options" in n for n in empty.data.notes)


# ------------------------------------------------------------------ hotels
async def test_hotels_total_is_computed_in_python_and_limit_applied():
    res = await run_hotel_agent(Fixed(live([hotel("B", "150"), hotel("A", "80")])), REQ, max_nightly=Decimal("100"))
    h = res.data.hotels
    assert res.data.nights == 3 and [x.option.name for x in h] == ["A", "B"]
    assert [x.total_price for x in h] == [Decimal("240.00"), Decimal("450.00")]
    assert [x.within_limit for x in h] == [True, False] and res.data.highlights == {"cheapest": "A"}


async def test_hotel_ratings_only_shown_when_provider_has_them():
    none = await run_hotel_agent(Fixed(live([hotel("A", "80")])), REQ)
    assert "highest_rated" not in none.data.highlights and any("No ratings" in n for n in none.data.notes)
    rated = await run_hotel_agent(Fixed(live([hotel("A", "80", 7.5), hotel("B", "90", 9.1)])), REQ)
    assert rated.data.highlights["highest_rated"] == "B"


async def test_hotel_limit_with_no_match_and_unlimited_default():
    res = await run_hotel_agent(Fixed(live([hotel("A", "300")])), REQ, max_nightly=Decimal("100"))
    assert any("No option is within" in n for n in res.data.notes)
    assert (await run_hotel_agent(Fixed(live([hotel()])), REQ)).data.hotels[0].within_limit is None


async def test_demo_hotels_are_labelled_without_ratings_or_links():
    res = await run_hotel_agent(DemoHotelProvider(), REQ)
    assert res.data.provenance is Provenance.DEMO and res.data.disclaimer and res.data.booking_links == []
    assert all(h.option.rating is None for h in res.data.hotels)


async def test_hotel_agent_needs_dates():
    res = await run_hotel_agent(DemoHotelProvider(), REQ.model_copy(update={"end_date": None}))
    assert res.run.status.value == "needs_input"


# ------------------------------------------------------------------ weather
def day(cond="sunny", lo=10.0, hi=20.0, pop=10, kind="forecast"):
    return DailyWeather(provider="p", provenance=Provenance.LIVE, day=date(2027, 3, 1), temp_min_c=lo, temp_max_c=hi,
                        precipitation_probability_pct=pop, condition=cond, kind=kind)


@pytest.mark.parametrize("kwargs,suitable", [
    ({}, True), ({"pop": 60}, False), ({"pop": 59}, True), ({"cond": "Thunderstorm"}, False),
    ({"hi": 35.0}, False), ({"hi": 34.9}, True), ({"lo": 0.0}, False), ({"lo": 0.1}, True), ({"pop": None}, True),
])
def test_outdoor_suitability_rules(kwargs, suitable):
    a = assess_day(day(**kwargs))
    assert a.outdoor_suitable is suitable and bool(a.alternatives) is not suitable and bool(a.reasons) is not suitable


async def test_weather_report_separates_forecast_from_climate_averages():
    prov = Fixed(live([day(kind="climate_normal")]))
    res = await run_weather_agent(prov, REQ)
    assert res.data.data_kind == "climate_normal" and any("NOT a forecast" in n for n in res.data.notes)
    forecast = await run_weather_agent(Fixed(live([day()])), REQ)
    assert forecast.data.data_kind == "forecast" and forecast.data.notes == []
    mixed = await run_weather_agent(Fixed(live([day(), day(kind="climate_normal")])), REQ)
    assert mixed.data.data_kind == "mixed"


async def test_weather_demo_is_never_labelled_forecast_and_empty_is_none():
    res = await run_weather_agent(DemoWeatherProvider(), REQ)
    assert len(res.data.days) == 4 and res.data.data_kind == "climate_normal" and res.data.disclaimer
    assert (await run_weather_agent(Fixed(live([])), REQ)).data.data_kind == "none"
    assert (await run_weather_agent(DemoWeatherProvider(), REQ.model_copy(update={"start_date": None}))
            ).run.status.value == "needs_input"


# ------------------------------------------------------------------ discovery
def place(pid, lat, lon, cat=PlaceCategory.CAFE, opens="09:00"):
    return Place(provider="p", provenance=Provenance.LIVE, place_id=pid, name=pid, category=cat, latitude=lat,
                 longitude=lon, opens=opens, closes="18:00" if opens else None)


def test_nearby_places_sorted_by_distance_and_radius_respected():
    places = [place("a", 38.7000, -9.1400), place("b", 38.7010, -9.1400), place("c", 38.7200, -9.1400),
              place("d", 39.7000, -9.1400)]
    found = nearby_places(places, "a", radius_km=5)
    assert [p.place_id for p, _ in found] == ["b", "c"] and found[0][1] == pytest.approx(0.11, abs=0.02)
    assert nearby_places(places, "nope", 5) == [] and nearby_places(places, "a", 0.01) == []


async def test_discovery_groups_by_category_and_computes_centroid():
    res = await run_discovery_agent(Fixed(live([place("a", 10, 20), place("b", 12, 22, PlaceCategory.RESTAURANT)])),
                                    REQ)
    assert res.data.by_category == {"cafe": ["a"], "restaurant": ["b"]} and res.data.centroid == (11.0, 21.0)


async def test_discovery_does_not_assume_opening_hours_and_needs_destination():
    res = await run_discovery_agent(Fixed(live([place("a", 1, 1, opens=None)])), REQ)
    assert any("unknown opening hours" in n for n in res.data.notes)
    assert (await run_discovery_agent(Fixed(live([])), REQ)).data.notes == ["No places were found."]
    assert (await run_discovery_agent(DemoDiscoveryProvider(), REQ.model_copy(update={"destination": None}))
            ).run.status.value == "needs_input"


async def test_demo_discovery_is_labelled_and_limits_categories():
    res = await run_discovery_agent(DemoDiscoveryProvider(), REQ, categories=(PlaceCategory.CAFE,),
                                    limit_per_category=3)
    assert len(res.data.places) == 3 and res.data.provenance is Provenance.DEMO and res.warnings


# ------------------------------------------------------------------ budget
async def test_budget_arithmetic_is_exact_decimal():
    res = await run_budget_agent(REQ, flight=flight(price="500.00"), hotel=hotel(price="100.00"))
    plan = res.data
    by = {line.category: line.amount for line in plan.lines}
    # 2 travellers, 3 nights, 4 days: food 40*2*4, activities 25*2*4, transport 10*2*4; contingency 10% of 1400
    assert by == {"flights": Decimal("500.00"), "accommodation": Decimal("300.00"), "food": Decimal("320.00"),
                  "activities": Decimal("200.00"), "local_transport": Decimal("80.00"), "other": Decimal("140.00")}
    assert plan.total == Decimal("1540.00") and plan.remaining == Decimal("460.00") and plan.over_budget is False
    assert plan.complete and not plan.contains_demo_data and plan.unconverted == []
    assert sum(line.amount for line in plan.lines) == plan.total


async def test_budget_flags_over_budget_and_missing_budget():
    over = await run_budget_agent(REQ.model_copy(update={"budget_total": Decimal("1000")}),
                                  flight=flight(), hotel=hotel())
    assert over.data.over_budget is True and over.data.remaining == Decimal("-540.00")
    none = await run_budget_agent(REQ.model_copy(update={"budget_total": None}), flight=flight(), hotel=hotel())
    assert none.data.over_budget is None and none.data.remaining is None
    assert any("No budget" in n for n in none.data.notes)


async def test_budget_is_incomplete_without_flight_or_hotel_and_says_so():
    res = await run_budget_agent(REQ, flight=None, hotel=None)
    assert res.data.complete is False and not any(line.category in ("flights", "accommodation")
                                                  for line in res.data.lines)
    assert any("No flight selected" in n for n in res.data.notes)


async def test_budget_demo_data_is_marked_and_estimates_are_labelled_as_such():
    res = await run_budget_agent(REQ, flight=flight(prov=Provenance.DEMO), hotel=hotel(prov=Provenance.DEMO))
    assert res.data.contains_demo_data and any("not a real quote" in n for n in res.data.notes)
    food = next(line for line in res.data.lines if line.category == "food")
    assert food.provenance is Provenance.ESTIMATED and "PLACEHOLDER" in food.basis


async def test_budget_converts_with_decimal_rates_and_refuses_unknown_pairs():
    conv = StaticRatesConverter({("USD", "EUR"): Decimal("0.90")})
    res = await run_budget_agent(REQ, flight=flight(price="1000", currency="USD"), hotel=hotel(), converter=conv)
    assert next(x for x in res.data.lines if x.category == "flights").amount == Decimal("900.00")
    res = await run_budget_agent(REQ, flight=flight(currency="JPY"), hotel=hotel())
    assert res.data.complete is False and res.data.unconverted == ["flight (JPY->EUR)"]
    assert not any(x.category == "flights" for x in res.data.lines)


async def test_budget_savings_are_computed_differences_largest_first():
    res = await run_budget_agent(
        REQ, flight=flight("F1", "500"), hotel=hotel("H1", "100"),
        flight_alternatives=[flight("F2", "420"), flight("F3", "600")],
        hotel_alternatives=[hotel("H2", "70"), hotel("H3", "95")])
    assert [(s.description, s.saving) for s in res.data.savings] == [
        ("Stay at H2 instead of H1", Decimal("90.00")), ("Fly A F2 instead of F1", Decimal("80.00")),
        ("Stay at H3 instead of H1", Decimal("15.00"))]


async def test_budget_custom_assumptions_and_needs_dates():
    custom = BudgetAssumptions(food_per_person_day=Decimal("10"), activities_per_person_day=Decimal("0"),
                               local_transport_per_person_day=Decimal("0"), contingency_percent=Decimal("0"))
    res = await run_budget_agent(REQ, flight=flight(), hotel=hotel(), assumptions=custom)
    assert res.data.total == Decimal("500.00") + Decimal("300.00") + Decimal("80.00")
    assert (await run_budget_agent(REQ.model_copy(update={"start_date": None}), flight=None, hotel=None)
            ).run.status.value == "needs_input"


async def test_budget_rounding_is_half_up_to_cents():
    custom = BudgetAssumptions(food_per_person_day=Decimal("0.0025"), activities_per_person_day=Decimal("0"),
                               local_transport_per_person_day=Decimal("0"), contingency_percent=Decimal("0"))
    one = REQ.model_copy(update={"travelers": 1, "end_date": date(2027, 3, 2)})       # 1 night, 2 days -> 0.0050
    res = await run_budget_agent(one, flight=None, hotel=None, assumptions=custom)
    assert next(x for x in res.data.lines if x.category == "food").amount == Decimal("0.01")      # half-up, not down

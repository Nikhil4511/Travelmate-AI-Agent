import json
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest

from app.agents.budget import run_budget_agent
from app.agents.coordinator import run_coordinator_agent
from app.agents.critic import review, run_critic_agent
from app.agents.destination import run_destination_agent
from app.agents.discovery import run_discovery_agent
from app.agents.final import BOOKING_NOTICE, run_final_agent
from app.agents.flights import run_flight_agent
from app.agents.hotels import run_hotel_agent
from app.agents.itinerary import run_itinerary_agent
from app.agents.selection import pick_flight, pick_hotel
from app.agents.weather import run_weather_agent
from app.llm import LLMGateway
from app.schemas.agents import (
    BudgetLine,
    BudgetPlan,
    ItineraryActivity,
    ItineraryDay,
    ItineraryPlan,
    TravelPlan,
    TravelRequest,
)
from app.schemas.discovery import DiscoveryQuery, Place, PlaceCategory
from app.schemas.provider import Provenance
from app.services.discovery.demo import DemoDiscoveryProvider
from app.services.flights.demo import DemoFlightProvider
from app.services.hotels.demo import DemoHotelProvider
from app.services.weather.demo import DemoWeatherProvider
from tests.conftest import make_settings
from tests.fakes import ScriptedChatModel, ai
from tests.unit.test_agents_deterministic import Fixed, flight, hotel, live

NOW = datetime(2027, 3, 1, 9, 0, tzinfo=UTC)


def mkplace(pid, lat=38.70, lon=-9.14, cat=PlaceCategory.ATTRACTION):
    return Place(provider="p", provenance=Provenance.LIVE, place_id=pid, name=pid, category=cat, latitude=lat,
                 longitude=lon, opens="09:00", closes="18:00", typical_visit_minutes=60)
REQ = TravelRequest(destination="Lisbon", origin="Delhi", start_date=date(2027, 3, 1), end_date=date(2027, 3, 3),
                    travelers=2, budget_total=Decimal("5000"), currency="EUR", interests=["food"])


def act(start, end, kind="sightseeing", pid="a"):
    return ItineraryActivity(start_time=start, end_time=end, kind=kind, title="t", place_id=pid, notes="")


def itinerary(*days):
    return ItineraryPlan(days=[ItineraryDay(day_number=i, activities=list(d)) for i, d in enumerate(days, 1)])


GOOD = itinerary([act("09:00", "10:30")], [act("09:30", "11:00")], [act("10:00", "11:00")])


async def reports(**over):
    base = dict(
        flights=(await run_flight_agent(Fixed(live([flight(), flight("F2", "300")])), REQ)).data,
        hotels=(await run_hotel_agent(Fixed(live([hotel()])), REQ)).data,
        weather=(await run_weather_agent(DemoWeatherProvider(), REQ)).data,
        places=(await run_discovery_agent(Fixed(live([mkplace("a"), mkplace("b", 38.701)])), REQ)).data)
    base.update(over)
    return base


async def critique(plan=GOOD, **over):
    r = await reports()
    budget = (await run_budget_agent(REQ, flight=pick_flight(r["flights"]), hotel=pick_hotel(r["hotels"]))).data
    args = dict(itinerary=plan, budget=budget, **r) | over
    return (await run_critic_agent(REQ, now=NOW, **args)).data


# ------------------------------------------------------------------ critic
async def test_clean_live_plan_is_approved_with_only_informational_findings():
    live_weather = (await run_weather_agent(Fixed(live([])), REQ)).data
    rep = await critique(weather=live_weather)
    assert rep.verdict == "approve" and not [i for i in rep.issues if i.severity == "error"]
    assert {"itinerary_rules", "budget_consistency", "data_quality"} <= set(rep.checks_run)


async def test_demo_data_and_unverified_research_are_flagged_not_hidden():
    rep = await critique(weather=(await run_weather_agent(DemoWeatherProvider(), REQ)).data)
    codes = {i.code for i in rep.issues}
    assert "DEMO_DATA" in codes and "NOT_A_FORECAST" in codes


@pytest.mark.parametrize("bad,code", [
    (itinerary([act("09:00", "10:30"), act("10:00", "11:00", pid="b")], [act("09:00", "10:00")],
               [act("09:00", "10:00")]), "OVERLAP"),
    (itinerary([act("09:00", "10:00", pid="ghost")], [act("09:00", "10:00")], [act("09:00", "10:00")]),
     "UNKNOWN_PLACE"),
    (itinerary([act("09:00", "10:00")]), "DAY_NUMBERS"),
])
async def test_itinerary_errors_make_the_verdict_revise_with_code_generated_requests(bad, code):
    rep = await critique(bad)
    assert rep.verdict == "revise" and code in {i.code for i in rep.issues}
    assert rep.revision_requests and all("untrusted" not in r for r in rep.revision_requests)


async def test_over_budget_requests_cheaper_options():
    over = REQ.model_copy(update={"budget_total": Decimal("500")})
    r = await reports()
    budget = (await run_budget_agent(over, flight=pick_flight(r["flights"]), hotel=pick_hotel(r["hotels"]))).data
    rep = review(over, itinerary=GOOD, budget=budget, now=NOW, destination=None, **r)
    assert rep.verdict == "revise" and any("cheaper" in x for x in rep.revision_requests)


async def test_inconsistent_budget_arithmetic_is_caught_and_blocks():
    r = await reports()
    budget = (await run_budget_agent(REQ, flight=pick_flight(r["flights"]), hotel=pick_hotel(r["hotels"]))).data
    tampered = BudgetPlan.model_validate({**budget.model_dump(), "total": budget.total + Decimal("1.00")})
    rep = review(REQ, itinerary=GOOD, budget=tampered, now=NOW, destination=None, **r)
    assert "BUDGET_INCONSISTENT" in {i.code for i in rep.issues} and rep.verdict == "blocked"


async def test_missing_inputs_or_itinerary_block_instead_of_asking_for_a_revision():
    rep = await critique(None)
    assert rep.verdict == "blocked" and "NO_ITINERARY" in {i.code for i in rep.issues}
    rep = review(REQ.model_copy(update={"origin": None}), itinerary=GOOD, budget=None, weather=None, flights=None,
                 hotels=None, places=None, destination=None, now=NOW)
    assert rep.verdict == "blocked" and {"MISSING_INFO", "MISSING_SECTION", "NO_BUDGET_ESTIMATE"} <= {
        i.code for i in rep.issues}


async def test_weather_conflict_for_outdoor_activity_on_a_bad_day():
    rainy = (await run_weather_agent(Fixed(live([_day(date(2027, 3, d), "rain", 90) for d in (1, 2, 3)])), REQ)).data
    pl = (await run_discovery_agent(Fixed(live([mkplace("a")])), REQ)).data
    rep = await critique(weather=rainy, places=pl)
    conflicts = [i for i in rep.issues if i.code == "WEATHER_CONFLICT"]
    # a real FORECAST of rain is an error a re-plan can fix ...
    assert {i.day for i in conflicts} == {1, 2, 3} and {i.severity for i in conflicts} == {"error"}
    assert rep.verdict == "revise" and any("WEATHER_CONFLICT" in r for r in rep.revision_requests)
    # ... but climate averages are only a caution
    normals = (await run_weather_agent(Fixed(live([_day(date(2027, 3, d), "rain", 90, "climate_normal")
                                                   for d in (1, 2, 3)])), REQ)).data
    soft = await critique(weather=normals, places=pl)
    assert {i.severity for i in soft.issues if i.code == "WEATHER_CONFLICT"} == {"warning"}
    assert soft.verdict == "approve"


def _day(d, cond, pop, kind="forecast"):
    from app.schemas.weather import DailyWeather
    return DailyWeather(provider="p", provenance=Provenance.LIVE, day=d, temp_min_c=10, temp_max_c=18,
                        precipitation_probability_pct=pop, condition=cond, kind=kind)


async def test_geographic_spread_and_stale_live_data_are_warned():
    pl = (await run_discovery_agent(Fixed(live([mkplace("a"), mkplace("far", lat=40.5)])), REQ)).data
    plan = itinerary([act("09:00", "10:00"), act("18:00", "18:30", pid="far")], [act("09:00", "10:00")],
                     [act("09:00", "10:00")])
    rep = await critique(plan, places=pl)
    assert "GEO_SPREAD" in {i.code for i in rep.issues}
    old = flight()
    old = old.model_copy(update={"fetched_at": NOW - timedelta(days=2)})
    stale = (await run_flight_agent(Fixed(live([old])), REQ)).data
    assert "STALE_DATA" in {i.code for i in (await critique(flights=stale)).issues}


async def test_critic_uses_coordinator_output_or_request_and_never_raises_on_empty():
    from app.schemas.agents import CoordinatorOutput
    out = CoordinatorOutput(request=REQ, missing=[], questions=[], assumptions=[])
    res = await run_critic_agent(out, itinerary=None, now=NOW)
    assert res.ok and res.data.verdict == "blocked"


# ------------------------------------------------------------------ final plan
async def build(**over):
    r = await reports()
    budget = (await run_budget_agent(REQ, flight=pick_flight(r["flights"]), hotel=pick_hotel(r["hotels"]))).data
    rev = (await run_critic_agent(REQ, itinerary=GOOD, budget=budget, now=NOW, **r)).data
    args = dict(itinerary=GOOD, budget=budget, review=rev, now=NOW) | r | over
    return await run_final_agent(REQ, **args)


async def test_complete_plan_validates_as_json_and_selects_cheapest_options():
    res = await build()
    plan = res.data
    assert res.ok and plan.status == "complete" and plan.selected_flight == "F2" and plan.selected_hotel == "H1"
    assert TravelPlan.model_validate(json.loads(plan.model_dump_json())) == plan
    assert plan.schema_version == "1" and "2-night trip to Lisbon from Delhi for 2 travellers" in plan.summary
    assert BOOKING_NOTICE in plan.warnings and "SAMPLE data" in plan.summary      # the fixture's weather is demo
    live_only = (await run_final_agent(REQ, flights=plan.flights, hotels=plan.hotels, now=NOW)).data
    assert "SAMPLE" not in live_only.summary                                      # and live-only data is not labelled


async def test_summary_numbers_come_from_the_budget_not_from_text_generation():
    plan = (await build()).data
    assert f"Estimated total: {plan.budget.total} EUR." in plan.summary


async def test_demo_data_is_labelled_in_summary_warnings_sources_and_next_steps():
    flights = (await run_flight_agent(DemoFlightProvider(), REQ)).data
    hotels = (await run_hotel_agent(DemoHotelProvider(), REQ)).data
    weather = (await run_weather_agent(DemoWeatherProvider(), REQ)).data
    places = (await run_discovery_agent(DemoDiscoveryProvider(), REQ)).data
    plan = (await run_final_agent(REQ, flights=flights, hotels=hotels, weather=weather, places=places,
                                  now=NOW)).data
    assert "SAMPLE data" in plan.summary and any("Sample data" in w for w in plan.warnings)
    assert {s.area for s in plan.data_sources if s.provenance is Provenance.DEMO} == {
        "flights", "hotels", "weather", "places"}
    assert any("live flight and hotel providers" in s for s in plan.next_steps) and plan.status == "partial"


async def test_unapproved_or_missing_parts_make_the_plan_partial_and_surface_issues():
    bad = itinerary([act("09:00", "10:30"), act("10:00", "11:00", pid="b")], [act("09:00", "10:00")],
                    [act("09:00", "10:00")])
    r = await reports()
    rev = (await run_critic_agent(REQ, itinerary=bad, now=NOW, **r)).data
    plan = (await run_final_agent(REQ, itinerary=bad, review=rev, now=NOW, **r)).data
    assert plan.status == "partial" and any(w.startswith("OVERLAP") for w in plan.warnings)
    assert any("Review the listed issues" in s for s in plan.next_steps)


async def test_incomplete_request_gives_needs_input_and_no_invented_summary_details():
    plan = (await run_final_agent(REQ.model_copy(update={"origin": None, "end_date": None}), now=NOW)).data
    assert plan.status == "needs_input" and plan.itinerary is None and "not complete yet" in plan.summary
    assert any("clarification" in s for s in plan.next_steps)


async def test_model_knowledge_is_a_labelled_source_and_warning():
    from app.schemas.agents import DestinationBrief
    brief = DestinationBrief(destination="Lisbon", overview="o", attractions=[], hidden_gems=[], best_seasons=[],
                             cultural_notes=[], alternatives=[])
    plan = (await run_final_agent(REQ, destination=brief, now=NOW)).data
    assert any(s.provenance == "model_knowledge" for s in plan.data_sources)
    assert any("unverified" in w for w in plan.warnings) and plan.destination.sources == []


async def test_warnings_are_deduplicated_and_budget_over_run_is_stated():
    over = BudgetPlan(currency="EUR", lines=[BudgetLine(category="other", label="x", amount=Decimal("100"),
                      currency="EUR", basis="b", provenance=Provenance.ESTIMATED)], total=Decimal("100"),
                      budget=Decimal("50"), remaining=Decimal("-50"), over_budget=True, complete=True, unconverted=[],
                      contains_demo_data=False, savings=[], assumptions=(await _assumptions()), notes=["n", "n"])
    plan = (await run_final_agent(REQ, budget=over, extra_warnings=["n", "n"], now=NOW)).data
    assert plan.warnings.count("n") == 1 and "50 EUR over the stated budget" in plan.summary


async def _assumptions():
    from app.schemas.agents import BudgetAssumptions
    return BudgetAssumptions()


async def test_selection_prefers_hotels_within_the_limit_and_handles_empty_reports():
    from decimal import Decimal as D
    rep = (await run_hotel_agent(Fixed(live([hotel("Cheap", "50"), hotel("Mid", "90")])), REQ,
                                 max_nightly=D("40"))).data
    assert pick_hotel(rep).name == "Cheap"                                   # none within limit -> cheapest overall
    rep = (await run_hotel_agent(Fixed(live([hotel("Cheap", "50"), hotel("Mid", "90")])), REQ,
                                 max_nightly=D("60"))).data
    assert pick_hotel(rep).name == "Cheap" and pick_hotel(None) is None and pick_flight(None) is None


# ------------------------------------------------------------------ all ten agents chained (no LangGraph yet)
async def test_every_agent_runs_in_sequence_and_produces_a_valid_labelled_plan():
    intent = {"destination": "Lisbon", "origin": "Delhi", "start_date": "2027-03-01", "end_date": "2027-03-03",
              "travelers": 2, "budget_total": 5000, "currency": "EUR", "interests": ["food"], "missing_info": []}
    brief = {"overview": "A hilly coastal capital.", "attractions": ["Old town"], "hidden_gems": [],
             "best_seasons": ["Spring"], "cultural_notes": [], "alternatives": ["Porto"]}
    places = (await DemoDiscoveryProvider().search(DiscoveryQuery(destination="Lisbon"))).items
    attraction = next(p for p in places if p.category.value == "attraction")
    meal = next(p for p in places if p.category.value == "restaurant")
    day = [{"start_time": "10:00", "end_time": "11:00", "kind": "sightseeing", "title": "Visit", "place_id":
            attraction.place_id, "notes": ""}, {"start_time": "13:00", "end_time": "14:00", "kind": "meal",
            "title": "Lunch", "place_id": meal.place_id, "notes": ""}]
    plan_json = {"days": [{"day_number": i, "activities": day} for i in (1, 2, 3)]}
    model = ScriptedChatModel(script=[ai(json.dumps(intent)), ai(json.dumps(brief)), ai(json.dumps(plan_json))],
                              calls=[])
    gateway = LLMGateway(make_settings(), model_factory=lambda tier: model)

    coordinated = await run_coordinator_agent(gateway, "Lisbon for 2 from Delhi, 1-3 March 2027, 5000 EUR",
                                              today=date(2026, 11, 10))
    assert coordinated.ok
    req = coordinated.data.request
    destination = await run_destination_agent(gateway, req)
    flights = await run_flight_agent(DemoFlightProvider(), req)
    hotels = await run_hotel_agent(DemoHotelProvider(), req)
    weather = await run_weather_agent(DemoWeatherProvider(), req)
    discovery = await run_discovery_agent(DemoDiscoveryProvider(), req)
    plan_result = await run_itinerary_agent(gateway, req, discovery.data.places, weather.data)
    budget = await run_budget_agent(req, flight=pick_flight(flights.data), hotel=pick_hotel(hotels.data),
                                    flight_alternatives=flights.data.options, hotel_alternatives=[
                                        h.option for h in hotels.data.hotels])
    critic = await run_critic_agent(req, itinerary=plan_result.data, places=discovery.data, budget=budget.data,
                                    weather=weather.data, flights=flights.data, hotels=hotels.data,
                                    destination=destination.data, now=datetime.now(UTC))
    final = await run_final_agent(
        req, destination=destination.data, flights=flights.data, hotels=hotels.data, weather=weather.data,
        places=discovery.data, budget=budget.data, itinerary=plan_result.data, review=critic.data)

    steps = [coordinated, destination, flights, hotels, weather, discovery, plan_result, budget, critic, final]
    assert [s.run.agent for s in steps] == ["coordinator", "destination_research", "flight_research", "hotel_research",
                                            "weather", "local_discovery", "itinerary", "budget", "critic",
                                            "final_response"]
    assert all(s.ok for s in steps), [(s.run.agent, s.error) for s in steps if not s.ok]
    plan = final.data
    assert plan.status == "complete" and plan.review.verdict == "approve"
    assert "SAMPLE data" in plan.summary and plan.budget.contains_demo_data
    assert len(model.calls) == 3                                    # only the three language agents used the model
    assert sum(s.run.tokens_in for s in steps) == 30

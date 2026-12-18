"""Do the repair paths work, and do they stop? Two layers, both measured programmatically with a scripted model:

1. Rule defects (overlap, closed, unknown place, link) are corrected INSIDE the Itinerary agent (one correction round).
   A model that cannot fix them never gets a flawed itinerary shipped.
2. Whole-plan defects (here: a zigzag route) are repaired by the Critic -> Itinerary revision loop, which must converge
   in one round when the model cooperates and stop at `max_revisions` when it does not.
"""

from __future__ import annotations

import json

import pytest

from app.schemas.agents import TravelPlan
from app.schemas.discovery import DiscoveryQuery, Place, PlaceCategory
from app.schemas.provider import Provenance, ProviderResult, ResultStatus
from app.services.discovery.demo import DemoDiscoveryProvider
from tests.fakes import ai
from tests.unit.test_workflow import BRIEF, PLACES, intent, make, start

A1, R1 = PLACES["attraction"][0], PLACES["restaurant"][0]


def day(*acts):
    return [{"start_time": s, "end_time": e, "kind": k, "title": "Stop", "place_id": p, "notes": ""}
            for s, e, k, p in acts]


def plan_json(*days) -> str:
    return json.dumps({"days": [{"day_number": i, "activities": d} for i, d in enumerate(days, 1)]})


QUIET = day(("10:00", "11:00", "sightseeing", A1), ("13:00", "14:00", "meal", R1))
GOOD = plan_json(QUIET, QUIET, QUIET)

# defect name -> (flawed plan, code the Critic must report)
DEFECTS = {
    "overlap": (plan_json(day(("10:00", "12:00", "sightseeing", A1), ("11:00", "12:30", "meal", R1)), QUIET, QUIET),
                "OVERLAP"),
    "closed": (plan_json(day(("07:30", "08:30", "sightseeing", A1), ("13:00", "14:00", "meal", R1)), QUIET, QUIET),
               "OUTSIDE_OPENING_HOURS"),
    "unknown place": (plan_json(day(("10:00", "11:00", "sightseeing", "ghost-place")), QUIET, QUIET), "UNKNOWN_PLACE"),
    "link": (json.dumps({"days": [{"day_number": i, "activities": [
        {"start_time": "10:00", "end_time": "11:00", "kind": "sightseeing", "title": "see www.example.com" if i == 1
         else "Stop", "place_id": A1, "notes": ""}]} for i in (1, 2, 3)]}), "UNSUPPORTED_LINK"),
}


@pytest.mark.parametrize("name", DEFECTS)
async def test_rule_defects_are_corrected_by_the_itinerary_agent_before_they_ever_reach_the_critic(name):
    """Rule-based defects (ids, hours, overlaps, links) are caught inside the Itinerary agent, which gets ONE correction
    round. The Critic's revision loop is for what the agent cannot see: routes, weather and the whole-plan view."""
    flawed, code = DEFECTS[name]
    graph, model, _ = make([ai(intent()), ai(json.dumps(BRIEF)), ai(flawed), ai(GOOD)])
    state = await start(graph)
    plan = TravelPlan.model_validate(state["plan"])
    assert plan.review.verdict == "approve" and plan.status == "complete" and state.get("revision_count", 0) == 0
    asked = " ".join(str(m.content) for m in model.calls[3]["messages"])
    assert code in asked, f"the {code} correction request never reached the model"


@pytest.mark.parametrize("name", DEFECTS)
async def test_a_model_that_cannot_fix_a_rule_defect_never_gets_a_flawed_itinerary_shipped(name):
    flawed, _ = DEFECTS[name]
    graph, _, _ = make([ai(intent()), ai(json.dumps(BRIEF)), *[ai(flawed)] * 12])
    plan = TravelPlan.model_validate((await start(graph))["plan"])
    assert plan.status != "complete" and plan.itinerary is None
    assert plan.review is not None and plan.review.verdict == "blocked"


class SpreadPlaces(DemoDiscoveryProvider):
    """Four attractions on a line (0, 13, 1, 14 km north) so one visiting order zigzags and another does not."""

    OFFSETS = (0.0, 0.12, 0.01, 0.13)

    async def search(self, query: DiscoveryQuery) -> ProviderResult[Place]:
        items = [Place(provider="test-places", provenance=Provenance.DEMO, place_id=f"line-{i}", name=f"Line {i} (sample)",
                       category=PlaceCategory.ATTRACTION, latitude=38.70 + o, longitude=-9.14, opens="08:00", closes="21:00",
                       typical_visit_minutes=60, rating=None, url=None) for i, o in enumerate(self.OFFSETS)]
        return ProviderResult[Place](status=ResultStatus.OK, provider="test-places", provenance=Provenance.DEMO,
                                     items=items, disclaimer="sample")


def sights(order):
    slots = [("09:00", "10:00"), ("12:00", "13:00"), ("15:00", "16:00"), ("18:00", "19:00")]
    return day(*[(s, e, "sightseeing", f"line-{i}") for (s, e), i in zip(slots, order, strict=True)])


async def test_a_zigzag_day_is_reordered_after_feedback_and_then_approved():
    zigzag = plan_json(sights([0, 1, 2, 3]), sights([0, 2, 1, 3]), sights([0, 2, 1, 3]))
    ordered = plan_json(sights([0, 2, 1, 3]), sights([0, 2, 1, 3]), sights([0, 2, 1, 3]))
    graph, model, _ = make([ai(intent()), ai(json.dumps(BRIEF)), ai(zigzag), ai(ordered)], discovery=SpreadPlaces())
    state = await start(graph)
    plan = TravelPlan.model_validate(state["plan"])
    assert state["revision_count"] == 1
    assert plan.review.verdict == "approve" and plan.status == "complete"
    assert plan.review.geography and plan.review.geography[0].route_km <= 1.2 * plan.review.geography[0].best_order_km
    asked = " ".join(str(m.content) for m in model.calls[3]["messages"])
    assert "ZIGZAG_ROUTE" in asked


async def test_a_model_that_keeps_zigzagging_stops_at_the_revision_cap_and_reports_it():
    zigzag = plan_json(sights([0, 1, 2, 3]), sights([0, 2, 1, 3]), sights([0, 2, 1, 3]))
    graph, model, _ = make([ai(intent()), ai(json.dumps(BRIEF)), *[ai(zigzag)] * 6], discovery=SpreadPlaces())
    state = await start(graph)
    plan = TravelPlan.model_validate(state["plan"])
    assert state["revision_count"] == 2 and len(model.calls) == 2 + 3                # 3 plans for max_revisions=2
    assert plan.status == "partial" and plan.review.verdict == "revise"
    assert any(w.startswith("ZIGZAG_ROUTE") for w in plan.warnings)

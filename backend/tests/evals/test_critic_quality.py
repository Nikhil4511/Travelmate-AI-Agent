"""Programmatic eval of the Critic: every labelled scenario must produce exactly the expected error codes, the expected
warnings and verdict. Reported as precision/recall over error codes so a regression shows as a number, not a vibe."""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.agents.budget import run_budget_agent
from app.agents.critic import review
from app.agents.discovery import run_discovery_agent
from app.agents.selection import pick_flight, pick_hotel
from tests.evals.dataset import CASES, Case
from tests.unit.test_agents_critic_final import NOW, REQ, reports
from tests.unit.test_agents_deterministic import Fixed, live


async def judge(case: Case):
    r = await reports()
    places = (await run_discovery_agent(Fixed(live(case.places)), REQ)).data
    request = REQ
    if case.budget_total is not None:
        request = REQ.model_copy(update={"budget_total": Decimal(case.budget_total)})
    budget = (await run_budget_agent(request, flight=pick_flight(r["flights"]), hotel=pick_hotel(r["hotels"]))).data
    return review(request, itinerary=case.plan, budget=budget, now=NOW, destination=None,
                  **{**r, "places": places})


@pytest.mark.parametrize("case", CASES, ids=[c.name for c in CASES])
async def test_critic_scenario(case: Case):
    report = await judge(case)
    errors = {i.code for i in report.issues if i.severity == "error"}
    seen = {i.code for i in report.issues}
    assert errors == set(case.errors), f"errors {sorted(errors)} != expected {sorted(case.errors)}"
    assert set(case.warnings) <= seen, f"missing warnings {sorted(set(case.warnings) - seen)}"
    assert not (set(case.absent) & seen), f"false alarms {sorted(set(case.absent) & seen)}"
    assert report.verdict == case.verdict
    if case.fixable_text:
        assert any(case.fixable_text in request for request in report.revision_requests)
    if case.verdict == "revise":
        assert report.revision_requests, "a revise verdict must tell the Itinerary agent what to fix"


async def test_overall_precision_and_recall_are_perfect_and_the_dataset_is_broad_enough():
    tp = fp = fn = 0
    for case in CASES:
        report = await judge(case)
        errors = {i.code for i in report.issues if i.severity == "error"}
        tp += len(errors & case.errors)
        fp += len(errors - case.errors)
        fn += len(case.errors - errors)
    precision, recall = tp / (tp + fp), tp / (tp + fn)
    print(f"critic eval: {len(CASES)} scenarios, error-code precision={precision:.2f} recall={recall:.2f}")
    assert precision == 1.0 and recall == 1.0
    assert len(CASES) >= 18 and len({c for case in CASES for c in case.errors}) >= 11

"""Supervisor routing: a pure function of the state, so every decision is testable and cannot be talked into anything.

The supervisor is deliberately NOT an LLM. Which agent runs next follows from what is already done and what the Critic
found; asking a model would add cost, latency and a way for text to steer the workflow.
"""

from __future__ import annotations

from typing import Any

from app.agents.critic import REVISION_TEXT
from app.agents.langgraph.state import RESEARCH_NODES

END = "__end__"
MAX_CLARIFICATION_ROUNDS = 3
# A re-plan cannot make a trip cheaper than the cheapest options already chosen, so it does not trigger a revision.
NOT_FIXED_BY_REPLAN = {"OVER_BUDGET"}


def replannable_requests(review: dict[str, Any] | None) -> list[str]:
    """Revision requests that re-planning the itinerary can actually address."""
    if not review:
        return []
    error_codes = {i["code"] for i in review["issues"] if i["severity"] == "error"}
    if not error_codes - NOT_FIXED_BY_REPLAN:
        return []                                              # only unfixable-by-replan problems remain
    over_budget_text = REVISION_TEXT["OVER_BUDGET"]
    return [r for r in review.get("revision_requests", []) if r != over_budget_text]


def decide(state: dict[str, Any], *, max_revisions: int) -> list[str]:
    """Names of the nodes to run next (several = in parallel), or [END]."""
    stages: dict[str, str] = state.get("stages", {})
    if "final" in stages:
        return [END]

    coordinator = stages.get("coordinator")
    if coordinator is None:
        return ["coordinator"]
    if coordinator == "failed":
        return [END]                                           # could not even understand the request
    if coordinator == "needs_input":
        if state.get("clarification_rounds", 0) >= MAX_CLARIFICATION_ROUNDS:
            return [END]
        return ["ask_user"]

    pending = [name for name in RESEARCH_NODES if name not in stages]
    if pending:
        return pending                                         # independent research runs in parallel
    for name in ("budget", "itinerary", "critic"):
        if name not in stages:
            return [name]

    review = state.get("review") or {}
    if (review.get("verdict") == "revise" and state.get("revision_count", 0) < max_revisions
            and replannable_requests(review)):
        return ["revise"]
    return ["final"]

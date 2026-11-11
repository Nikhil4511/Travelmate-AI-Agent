"""Shared workflow state.

Values are JSON-compatible (Pydantic `model_dump(mode="json")`), never live objects, so every checkpoint can be
serialised, stored in PostgreSQL and resumed by a different process. Nodes re-validate with the Pydantic models.
Parallel branches write distinct keys; list/dict fields that several nodes append to use explicit reducers.
"""

from __future__ import annotations

import operator
from typing import Annotated, Any, TypedDict

from pydantic import BaseModel

RESEARCH_NODES = ("destination", "flights", "hotels", "weather", "discovery")


def merge_stages(old: dict[str, str] | None, new: dict[str, str | None] | None) -> dict[str, str]:
    """name -> 'done' | 'failed' | 'needs_input'. A None value removes the entry (used to re-open a stage)."""
    merged = dict(old or {})
    for key, value in (new or {}).items():
        if value is None:
            merged.pop(key, None)
        else:
            merged[key] = value
    return merged


class PlanState(TypedDict, total=False):
    # inputs
    user_text: str
    today: str
    clarifications: Annotated[list[str], operator.add]      # the traveller's answers, in order
    clarification_rounds: int
    # progress
    stages: Annotated[dict[str, str], merge_stages]
    route_log: Annotated[list[str], operator.add]           # every supervisor decision (observability and tests)
    next: list[str]
    # running | awaiting_input | needs_input | partial | complete | failed
    status: str
    questions: list[str]
    # agent outputs (JSON dicts)
    coordinator: dict[str, Any] | None
    request: dict[str, Any] | None
    destination: dict[str, Any] | None
    flights: dict[str, Any] | None
    hotels: dict[str, Any] | None
    weather: dict[str, Any] | None
    places: dict[str, Any] | None
    budget: dict[str, Any] | None
    itinerary: dict[str, Any] | None
    review: dict[str, Any] | None
    plan: dict[str, Any] | None
    # revision loop
    revision_count: int
    revision_requests: list[str]
    # accounting and diagnostics
    runs: Annotated[list[dict[str, Any]], operator.add]     # one entry per agent attempt (-> agent_execution_logs)
    warnings: Annotated[list[str], operator.add]
    tokens_used: Annotated[int, operator.add]


def dump(model: BaseModel | None) -> dict[str, Any] | None:
    return None if model is None else model.model_dump(mode="json")

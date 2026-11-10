"""Destination Research Agent.

Without a live search source this agent can only use the model's general knowledge, and it says so: `grounding` and
the empty `sources` list are set by code, never by the model, and the model is forbidden from emitting links.
Live, cited research arrives with a search provider in a later phase.
"""

from __future__ import annotations

import re

from pydantic import BaseModel, ConfigDict, field_validator

from app.agents.base import AgentResult, execute, needs_input, ok
from app.agents.prompts import load_prompt, untrusted
from app.llm import LLMGateway, RunBudget
from app.schemas.agents import DestinationBrief, TravelRequest

AGENT = "destination_research"
MAX_ITEMS, MAX_ITEM_CHARS, MAX_OVERVIEW_CHARS = 8, 240, 900
_URL = re.compile(r"(?i)https?://|www\.|\b[a-z0-9-]+\.(com|net|org|io|gov|edu)\b")
UNVERIFIED = "Destination notes are from the AI model's general knowledge: unverified, with no sources."


class DestinationDraft(BaseModel):
    """What the model must produce (strict-mode friendly: all required, no defaults)."""

    model_config = ConfigDict(extra="forbid")

    overview: str
    attractions: list[str]
    hidden_gems: list[str]
    best_seasons: list[str]
    cultural_notes: list[str]
    alternatives: list[str]

    @field_validator("overview")
    @classmethod
    def _overview(cls, value: str) -> str:
        value = value.strip()
        if not value or len(value) > MAX_OVERVIEW_CHARS:
            raise ValueError("overview must be 1-900 characters")
        if _URL.search(value):
            raise ValueError("links are not allowed")
        return value

    @field_validator("attractions", "hidden_gems", "best_seasons", "cultural_notes", "alternatives")
    @classmethod
    def _items(cls, value: list[str]) -> list[str]:
        if len(value) > MAX_ITEMS:
            raise ValueError("too many items")
        cleaned = [item.strip() for item in value if item.strip()]
        if any(len(item) > MAX_ITEM_CHARS for item in cleaned):
            raise ValueError("item too long")
        if any(_URL.search(item) for item in cleaned):
            raise ValueError("links are not allowed")
        return cleaned


async def run_destination_agent(
    gateway: LLMGateway, request: TravelRequest, *, budget: RunBudget | None = None,
) -> AgentResult[DestinationBrief]:
    async def body() -> AgentResult[DestinationBrief]:
        if not request.destination:
            return needs_input(AGENT, ["destination"])
        month = request.start_date.strftime("%B") if request.start_date else "not specified"
        result = await gateway.structured(
            DestinationDraft, load_prompt("destination_research", 1),
            {"destination": untrusted("destination", request.destination, max_chars=200),
             "interests": untrusted("interests", ", ".join(request.interests) or "none stated", max_chars=400),
             "month": month},
            node=AGENT, budget=budget,
        )
        d = result.data
        brief = DestinationBrief(
            destination=request.destination, overview=d.overview, attractions=d.attractions,
            hidden_gems=d.hidden_gems, best_seasons=d.best_seasons, cultural_notes=d.cultural_notes,
            alternatives=d.alternatives,           # grounding and sources keep their code-set defaults
        )
        return ok(AGENT, brief, warnings=[UNVERIFIED], usages=result.usages)

    return await execute(AGENT, body)

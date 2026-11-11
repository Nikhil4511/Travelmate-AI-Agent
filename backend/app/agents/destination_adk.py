"""Destination Research via the optional ADK specialist.

Same contract as `destination.py`: same prompt, same validation (`DestinationDraft`: no links, bounded lists), and
`grounding` / `sources` stay code-set. Only the transport differs (ADK -> LiteLLM instead of the LangChain gateway).
There is NO silent fallback to the other implementation: a failure here is a failed stage, visible in the run log.
"""

from __future__ import annotations

import json
import time

from pydantic import ValidationError

from app.agents.adapters.base import SpecialistAgent, SpecialistInput
from app.agents.base import AgentResult, execute, needs_input, ok
from app.agents.destination import AGENT, UNVERIFIED, DestinationDraft
from app.agents.prompts import load_prompt, untrusted
from app.core.exceptions import LLMInvalidOutput
from app.llm import RunBudget
from app.llm.usage import LLMUsage
from app.schemas.agents import DestinationBrief, TravelRequest

SPECIALIST_NAME = "destination_research"


def build_instruction() -> str:
    """The shared system prompt plus the exact JSON shape required (the schema comes from our own model)."""
    system = load_prompt("destination_research", 1).render(
        destination="{destination}", interests="{interests}", month="{month}")[0].content
    schema = json.dumps(DestinationDraft.model_json_schema())
    rule = "Answer with ONE JSON object only (no prose, no code fence) matching this JSON schema:"
    return f"{system}\n\n{rule}\n{schema}"


def _task(request: TravelRequest) -> str:
    month = request.start_date.strftime("%B") if request.start_date else "not specified"
    destination = untrusted("destination", request.destination or "", max_chars=200)
    interests = untrusted("interests", ", ".join(request.interests) or "none stated", max_chars=400)
    return (f"Destination: {destination}\n"
            f"Traveller interests: {interests}\n"
            f"Planned travel month: {month}")


async def run_destination_agent_adk(
    specialist: SpecialistAgent, request: TravelRequest, *, model: str = "adk", budget: RunBudget | None = None,
) -> AgentResult[DestinationBrief]:
    async def body() -> AgentResult[DestinationBrief]:
        if not request.destination:
            return needs_input(AGENT, ["destination"])
        if budget is not None:
            budget.check()
        started = time.perf_counter()
        output = await specialist.run(SpecialistInput(task=_task(request)))
        usage = LLMUsage(node=AGENT, tier="fast", model=model, prompt_version="destination_research@v1+adk",
                         tokens_in=output.tokens_in, tokens_out=output.tokens_out,
                         latency_ms=int((time.perf_counter() - started) * 1000), attempts=1)
        if budget is not None:
            budget.record(usage)          # ADK tokens count against the same run budget
        try:
            draft = DestinationDraft.model_validate(output.data)
        except ValidationError:
            raise LLMInvalidOutput("The AI answer did not match the required format.") from None
        brief = DestinationBrief(
            destination=request.destination, overview=draft.overview, attractions=draft.attractions,
            hidden_gems=draft.hidden_gems, best_seasons=draft.best_seasons, cultural_notes=draft.cultural_notes,
            alternatives=draft.alternatives,
        )
        return ok(AGENT, brief, warnings=[UNVERIFIED], usages=[usage])

    return await execute(AGENT, body)

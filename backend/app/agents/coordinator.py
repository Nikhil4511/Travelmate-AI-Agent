"""Travel Coordinator Agent: free text -> a structured TravelRequest, plus what must still be asked.

The model only EXTRACTS (TripIntent). What is missing, what is invalid and which question to ask are decided here in
plain Python from the extracted values, so a model that claims "nothing is missing" cannot skip a clarification.
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from decimal import Decimal

from app.agents.base import AgentResult, AgentRun, AgentStatus, execute, needs_input
from app.agents.prompts import load_prompt, untrusted
from app.llm import LLMGateway, RunBudget
from app.schemas.agents import CoordinatorOutput, TravelRequest
from app.schemas.intent import TripIntent

AGENT = "coordinator"
MAX_INPUT_CHARS = 4_000
_CABINS = (
    ("premium_economy", re.compile(r"premium[\s-]*economy", re.I)),
    ("business", re.compile(r"business[\s-]*class|cabin class:\s*business", re.I)),
    ("first", re.compile(r"first[\s-]*class|cabin class:\s*first", re.I)),
    ("economy", re.compile(r"economy", re.I)),
)


_ONE_WAY = re.compile(r"one[\s-]*way|single\s+journey|flight type:\s*one way", re.I)
_PRICES_IN = re.compile(r"(?i:show prices in) ([A-Z]{3})\b")


def trip_type_from_text(text: str) -> str:
    """"one way" when the traveller asked for it (or our own "Flight type: one way." line); otherwise round trip."""
    return "one_way" if _ONE_WAY.search(text) else "round_trip"


def currency_from_text(text: str) -> str | None:
    """The currency we set ourselves with "Show prices in NPR."; None when absent or not one of the supported ones."""
    match = _PRICES_IN.search(text)
    return match.group(1) if match and match.group(1) in CURRENCIES else None


def cabin_from_text(text: str) -> str:
    """Cabin the traveller asked for ("business class", or our own "Cabin class: business." line); economy if none."""
    for name, pattern in _CABINS:
        if pattern.search(text):
            return name
    return "economy"
MAX_TRIP_DAYS = 90
MAX_DAYS_AHEAD = 3 * 365
DEFAULT_CURRENCY = "INR"      # India-only product: rupees unless the traveller picks a neighbouring country's currency
CURRENCIES = ("INR", "USD", "EUR", "NPR", "BDT", "LKR", "BTN", "PKR", "MVR")

QUESTIONS = {
    "destination": "Where would you like to go?",
    "origin": "Which city will you travel from?",
    "start date": "What day do you want to start the trip?",
    "end date": "What day do you want to return?",
}


def finalize(intent: TripIntent, today: date) -> CoordinatorOutput:
    """Apply the business rules to what the model extracted."""
    missing: list[str] = []
    questions: list[str] = []
    assumptions: list[str] = []

    def ask(item: str, question: str | None = None) -> None:
        missing.append(item)
        questions.append(question or QUESTIONS[item])

    if not intent.destination:
        ask("destination")
    if not intent.origin:
        ask("origin")

    start, end = intent.start_date, intent.end_date
    if start is None:
        ask("start date")
    elif start < today:
        start = None
        ask("start date", "That start date is in the past. Which upcoming date do you want to start?")
    elif start > today + timedelta(days=MAX_DAYS_AHEAD):
        start = None
        ask("start date", "That start date is too far ahead. Please give a date within the next 3 years.")
    if end is None:
        ask("end date")
    elif start is not None and end <= start:
        end = None
        ask("end date", "The return date must be after the start date. When do you want to return?")
    elif start is not None and (end - start).days > MAX_TRIP_DAYS:
        end = None
        ask("end date", f"Trips are limited to {MAX_TRIP_DAYS} days. Please choose an earlier return date.")

    travelers = intent.travelers
    if travelers is None:
        travelers = 1
        assumptions.append("Assuming 1 traveller (none was stated).")
    currency = intent.currency if intent.currency in CURRENCIES else DEFAULT_CURRENCY
    if intent.currency is None:
        assumptions.append(f"Showing prices in {DEFAULT_CURRENCY} (Indian rupees).")
    elif intent.currency not in CURRENCIES:
        assumptions.append("Prices are shown in Indian rupees (INR); the other currency in your request was not used.")
    if intent.budget_total is None:
        assumptions.append("No budget was given, so costs will not be compared with a budget.")

    request = TravelRequest(
        destination=intent.destination, origin=intent.origin, start_date=start, end_date=end, travelers=travelers,
        budget_total=Decimal(str(intent.budget_total)) if intent.budget_total is not None else None,
        currency=currency, interests=intent.interests,
    )
    return CoordinatorOutput(request=request, missing=missing, questions=questions, assumptions=assumptions)


async def run_coordinator_agent(
    gateway: LLMGateway, user_text: str, *, today: date, budget: RunBudget | None = None,
) -> AgentResult[CoordinatorOutput]:
    async def body() -> AgentResult[CoordinatorOutput]:
        text = user_text.strip()
        if not text:
            return needs_input(AGENT, ["trip description"])
        if len(text) > MAX_INPUT_CHARS:
            return needs_input(AGENT, [f"a shorter description (at most {MAX_INPUT_CHARS} characters)"])
        result = await gateway.structured(
            TripIntent, load_prompt("extract_trip_intent", 1),
            {"today": today.isoformat(), "request": untrusted("traveller_request", text, max_chars=MAX_INPUT_CHARS)},
            node=AGENT, budget=budget,
        )
        output = finalize(result.data, today)
        update: dict[str, str] = {"travel_class": cabin_from_text(text), "trip_type": trip_type_from_text(text)}
        if (chosen := currency_from_text(text)) is not None:
            update["currency"] = chosen
        request = output.request.model_copy(update=update)
        output = output.model_copy(update={"request": request})
        status = AgentStatus.OK if output.ready else AgentStatus.NEEDS_INPUT
        return AgentResult(run=AgentRun(AGENT, status, 0), data=output, usages=result.usages)

    return await execute(AGENT, body)

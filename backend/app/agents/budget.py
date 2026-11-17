"""Budget Optimization Agent: ALL arithmetic is Decimal in Python, never model-generated.

Every line states its basis and provenance. Flight and hotel lines carry the provider's provenance (so DEMO stays
DEMO); food, activities, transport and contingency are labelled PLACEHOLDER ESTIMATES from adjustable allowances.
A missing component or an unconvertible currency makes the plan `complete=False` instead of being silently skipped.
"""

from __future__ import annotations

from collections.abc import Sequence
from decimal import ROUND_HALF_UP, Decimal

from app.agents.base import AgentResult, execute, needs_input, ok
from app.schemas.agents import BudgetAssumptions, BudgetLine, BudgetPlan, SavingsIdea, TravelRequest
from app.schemas.provider import Provenance
from app.schemas.travel import FlightOption, HotelOption
from app.services.costs import CostFinding
from app.services.currency.base import CurrencyConverter, CurrencyUnavailable, IdentityConverter

AGENT = "budget"
CENT = Decimal("0.01")


def money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


async def run_budget_agent(
    request: TravelRequest, *, flight: FlightOption | None, hotel: HotelOption | None,
    flight_alternatives: Sequence[FlightOption] = (), hotel_alternatives: Sequence[HotelOption] = (),
    converter: CurrencyConverter | None = None, assumptions: BudgetAssumptions | None = None,
    researched: dict[str, CostFinding] | None = None,
) -> AgentResult[BudgetPlan]:
    converter = converter or IdentityConverter()
    assumptions = assumptions or BudgetAssumptions()
    researched = researched or {}

    async def body() -> AgentResult[BudgetPlan]:
        nights = request.nights
        if nights is None or nights < 1:
            return needs_input(AGENT, ["travel dates"])
        target, travelers, days = request.currency, request.travelers, nights + 1
        lines: list[BudgetLine] = []
        unconverted: list[str] = []
        noted_pairs: set[tuple[str, str]] = set()
        notes: list[str] = []

        async def to_target(amount: Decimal, currency: str, label: str) -> Decimal | None:
            try:
                conversion = await converter.convert(amount, currency, target)
            except CurrencyUnavailable:
                unconverted.append(f"{label} ({currency}->{target})")
                return None
            if conversion.source:
                stamp = f", {conversion.rate_date}" if conversion.rate_date else ""
                age = " (saved copy)" if conversion.provenance is Provenance.CACHED_LIVE else ""
                note = (f"Converted {currency} to {target} at {conversion.rate.normalize():f} "
                        f"({conversion.source}{stamp}){age}; rates change daily.")
                if (currency, target) not in noted_pairs:        # one note per pair, however many lines use it
                    noted_pairs.add((currency, target))
                    notes.append(note)
            return money(conversion.amount)

        flight_amount = hotel_amount = None            # converted once; reused for the savings comparison
        if flight is None:
            notes.append("No flight selected: transportation cost is not included.")
        elif (flight_amount := await to_target(flight.price, flight.currency, "flight")) is not None:
            lines.append(BudgetLine(category="flights", label=f"{flight.airline} {flight.flight_number}",
                                    amount=flight_amount,
                                    currency=target, provenance=flight.provenance,
                                    basis=f"provider price for the searched party ({flight.provider}, "
                                          f"{flight.provenance.value})"))
        if hotel is None:
            notes.append("No hotel selected: accommodation cost is not included.")
        elif (hotel_amount := await to_target(hotel.price_per_night * nights, hotel.currency, "hotel")) is not None:
            lines.append(BudgetLine(category="accommodation", label=hotel.name, amount=hotel_amount, currency=target,
                                    provenance=hotel.provenance,
                                    basis=f"{hotel.price_per_night} {hotel.currency} x {nights} nights "
                                          f"({hotel.provider}, {hotel.provenance.value})"))

        for category, label, per_day in (
            ("food", "Food", assumptions.food_per_person_day),
            ("activities", "Activities", assumptions.activities_per_person_day),
            ("local_transport", "Local transport", assumptions.local_transport_per_person_day),
        ):
            found = researched.get(category)
            if found is not None:
                lines.append(BudgetLine(
                    category=category, label=label, amount=money(found.per_person_day * travelers * days),
                    currency=target, provenance=Provenance.ESTIMATED, sources=found.sources,
                    basis=f"Median {found.per_person_day} {target} per person per day from {found.samples} web "
                          f"figures x {travelers} x {days} days"
                          + (" (one paid attraction per day)" if category == "activities" else "")
                          + "; estimated from public web pages, not a quote"))
                continue
            lines.append(BudgetLine(
                category=category, label=label, amount=money(per_day * travelers * days), currency=target,
                provenance=Provenance.ESTIMATED,
                basis=f"PLACEHOLDER allowance {per_day} {target} per person per day x {travelers} x {days} days; "
                      "not destination-specific (web research found too few figures)",
            ))
        subtotal = sum((line.amount for line in lines), Decimal(0))
        lines.append(BudgetLine(
            category="other", label="Contingency", amount=money(subtotal * assumptions.contingency_percent / 100),
            currency=target, provenance=Provenance.ESTIMATED,
            basis=f"{assumptions.contingency_percent}% of the lines above",
        ))
        total = money(sum((line.amount for line in lines), Decimal(0)))

        budget = money(request.budget_total) if request.budget_total is not None else None
        remaining = money(budget - total) if budget is not None else None
        complete = flight is not None and hotel is not None and not unconverted
        demo = any(line.provenance is Provenance.DEMO for line in lines)
        if demo:
            notes.append("Includes sample (demo) prices: this total is not a real quote.")
        if unconverted:
            notes.append("Some amounts could not be converted, so the total is incomplete.")
        if request.budget_total is None:
            notes.append("No budget was given, so no comparison is made.")

        savings: list[SavingsIdea] = []
        if flight is not None and flight_amount is not None:
            for alt in flight_alternatives:
                price = await to_target(alt.price, alt.currency, "alternative flight")
                if price is not None and price < flight_amount:
                    savings.append(SavingsIdea(description=f"Fly {alt.airline} {alt.flight_number} instead of "
                                                           f"{flight.flight_number}",
                                               saving=money(flight_amount - price), currency=target))
        if hotel is not None and hotel_amount is not None:
            for alt_hotel in hotel_alternatives:
                price = await to_target(alt_hotel.price_per_night * nights, alt_hotel.currency, "alternative hotel")
                if price is not None and price < hotel_amount:
                    savings.append(SavingsIdea(description=f"Stay at {alt_hotel.name} instead of {hotel.name}",
                                               saving=money(hotel_amount - price), currency=target))
        savings.sort(key=lambda s: s.saving, reverse=True)

        plan = BudgetPlan(
            currency=target, lines=lines, total=total, budget=budget, remaining=remaining,
            over_budget=None if remaining is None else remaining < 0, complete=complete, unconverted=unconverted,
            contains_demo_data=demo, savings=savings, assumptions=assumptions, notes=notes,
        )
        return ok(AGENT, plan, warnings=notes[:])

    return await execute(AGENT, body)

"""Typed outputs of the specialist agents (internal, computed in Python: not LLM-facing).

LLM-facing schemas (strict-mode rules) live next to the agents that need them.
Money is Decimal. Provenance is carried through so the final plan can say what is real, sample, or estimated.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.discovery import Place
from app.schemas.provider import Provenance
from app.schemas.travel import FlightOption, HotelOption
from app.schemas.weather import DailyWeather


class Frozen(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ------------------------------------------------------------------ coordinator
class TravelRequest(Frozen):
    destination: str | None
    origin: str | None
    start_date: date | None
    end_date: date | None
    travelers: int = Field(1, ge=1, le=20)
    budget_total: Decimal | None = None
    currency: str = Field("INR", pattern=r"^[A-Z]{3}$")
    interests: list[str] = Field(default_factory=list)
    travel_class: str = Field("economy", pattern=r"^(economy|premium_economy|business|first)$")
    trip_type: str = Field("round_trip", pattern=r"^(round_trip|one_way)$")

    @property
    def nights(self) -> int | None:
        return (self.end_date - self.start_date).days if self.start_date and self.end_date else None


class CoordinatorOutput(Frozen):
    request: TravelRequest
    missing: list[str]          # what must be asked before planning can start
    questions: list[str]        # one clarification question per missing item
    assumptions: list[str]      # defaults applied (e.g. 1 traveller), shown to the user

    @property
    def ready(self) -> bool:
        return not self.missing


# ------------------------------------------------------------------ destination research
class DestinationBrief(Frozen):
    destination: str
    overview: str
    attractions: list[str]
    hidden_gems: list[str]
    best_seasons: list[str]
    cultural_notes: list[str]
    alternatives: list[str]
    # Set by code, never by the model. Without a live search source this brief is the model's own knowledge.
    grounding: Literal["model_knowledge_unverified"] = "model_knowledge_unverified"
    sources: list[str] = Field(default_factory=list)


# ------------------------------------------------------------------ flights and hotels
class FlightReport(Frozen):
    provider: str
    provenance: Provenance
    disclaimer: str | None
    options: list[FlightOption]                 # sorted by price, then duration
    highlights: dict[str, str]                  # "cheapest" | "fastest" | "fewest_stops" -> flight_number
    airlines: list[str]
    price_min: Decimal | None
    price_max: Decimal | None
    booking_links: list[str]                    # only links a provider really returned
    notes: list[str]
    # What was searched, so the page can say it plainly (None on plans saved before these fields existed).
    trip_type: str | None = None                # "round_trip" | "one_way"
    travel_class: str | None = None             # the cabin that was searched
    travellers: int | None = None
    depart_date: date | None = None
    return_date: date | None = None


class RatedHotel(Frozen):
    option: HotelOption
    total_price: Decimal                        # price_per_night * nights, computed here
    within_limit: bool | None                   # None when no nightly limit was given


class HotelReport(Frozen):
    provider: str
    provenance: Provenance
    disclaimer: str | None
    nights: int
    hotels: list[RatedHotel]                    # sorted by price
    highlights: dict[str, str]                  # "cheapest" | "highest_rated" (only if ratings exist) -> hotel name
    booking_links: list[str]
    notes: list[str]


# ------------------------------------------------------------------ weather and discovery
class DayAssessment(Frozen):
    weather: DailyWeather
    outdoor_suitable: bool
    reasons: list[str]
    alternatives: list[str]


class WeatherReport(Frozen):
    provider: str
    provenance: Provenance
    disclaimer: str | None
    data_kind: Literal["forecast", "climate_normal", "mixed", "none"]
    attribution: str | None = None
    days: list[DayAssessment]
    notes: list[str]


class DiscoveryReport(Frozen):
    provider: str
    provenance: Provenance
    disclaimer: str | None
    attribution: str | None = None
    places: list[Place]
    by_category: dict[str, list[str]]           # category -> place_ids
    centroid: tuple[float, float] | None
    notes: list[str]


# ------------------------------------------------------------------ budget
class BudgetLine(Frozen):
    category: Literal["flights", "accommodation", "food", "activities", "local_transport", "other"]
    label: str
    amount: Decimal
    currency: str
    basis: str                                  # how the number was obtained, always stated
    provenance: Provenance
    sources: list[str] = []                     # links the figure was researched from, when it was


class SavingsIdea(Frozen):
    description: str
    saving: Decimal
    currency: str


class BudgetAssumptions(Frozen):
    """Default daily per-person allowances are PLACEHOLDER ESTIMATES, not destination-specific data."""

    food_per_person_day: Decimal = Decimal("40.00")
    activities_per_person_day: Decimal = Decimal("25.00")
    local_transport_per_person_day: Decimal = Decimal("10.00")
    contingency_percent: Decimal = Decimal("10")


class BudgetPlan(Frozen):
    currency: str
    lines: list[BudgetLine]
    total: Decimal
    budget: Decimal | None
    remaining: Decimal | None                   # budget - total (negative when over)
    over_budget: bool | None
    complete: bool                              # False when some line could not be converted or was not supplied
    unconverted: list[str]
    contains_demo_data: bool
    savings: list[SavingsIdea]
    assumptions: BudgetAssumptions
    notes: list[str]


# ------------------------------------------------------------------ itinerary and critic
ActivityKind = Literal["sightseeing", "meal", "relaxation", "transit", "free_time"]


class ItineraryActivity(Frozen):
    start_time: str                 # local "HH:MM"
    end_time: str
    kind: ActivityKind
    title: str
    place_id: str | None            # must reference a discovered place for sightseeing and meals
    notes: str


class ItineraryDay(Frozen):
    day_number: int = Field(ge=1)
    activities: list[ItineraryActivity]


class ItineraryPlan(Frozen):
    days: list[ItineraryDay]
    grounding: Literal["discovered_places_only"] = "discovered_places_only"


class Issue(Frozen):
    severity: Literal["error", "warning", "info"]
    code: str
    message: str
    day: int | None = None


class DayGeography(Frozen):
    """Estimated movement for one day (straight-line distances; not a routing result)."""

    day_number: int
    stops: int
    route_km: float
    best_order_km: float            # shortest possible order of the same stops: the gap shows wasted backtracking
    travel_minutes: int
    longest_hop_km: float


class CriticReport(Frozen):
    verdict: Literal["approve", "revise", "blocked"]   # blocked = information is missing, revising cannot fix it
    issues: list[Issue]
    revision_requests: list[str]                        # code-generated, safe to feed back to the Itinerary agent
    checks_run: list[str]
    geography: list[DayGeography] = Field(default_factory=list)


# ------------------------------------------------------------------ final plan (the JSON the frontend receives)
class DataSource(Frozen):
    area: str                      # flights | hotels | weather | places | currency | destination_notes
    provider: str
    provenance: Provenance | Literal["model_knowledge"]
    attribution: str | None = None


class TravelPlan(Frozen):
    schema_version: Literal["1"] = "1"
    status: Literal["complete", "partial", "needs_input"]
    generated_at: datetime
    summary: str
    request: TravelRequest
    destination: DestinationBrief | None
    flights: FlightReport | None
    selected_flight: str | None                          # flight_number
    hotels: HotelReport | None
    selected_hotel: str | None                           # hotel name
    weather: WeatherReport | None
    places: DiscoveryReport | None
    budget: BudgetPlan | None
    itinerary: ItineraryPlan | None
    review: CriticReport | None
    warnings: list[str]
    data_sources: list[DataSource]
    next_steps: list[str]

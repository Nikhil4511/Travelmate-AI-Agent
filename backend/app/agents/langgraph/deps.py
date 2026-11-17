"""Everything the graph needs from outside, injected once per run (so tests swap in fakes)."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from app.agents.adapters.base import SpecialistAgent
from app.core.config import Settings
from app.llm import LLMGateway
from app.services.currency.base import CurrencyConverter, IdentityConverter
from app.services.discovery.base import DiscoveryProvider
from app.services.flights.base import FlightProvider
from app.services.hotels.base import HotelProvider
from app.services.weather.base import WeatherProvider
from app.services.websearch.base import WebSearchProvider

RETRYABLE_CODES = frozenset({
    "provider_timeout", "provider_rate_limited", "provider_error", "llm_rate_limited", "llm_timeout",
    "llm_unavailable", "node_timeout",
})


@dataclass
class GraphDeps:
    settings: Settings
    gateway: LLMGateway
    flights: FlightProvider
    hotels: HotelProvider
    weather: WeatherProvider
    discovery: DiscoveryProvider
    converter: CurrencyConverter = field(default_factory=IdentityConverter)
    web_search: WebSearchProvider | None = None   # researches daily costs for the budget; None = placeholders
    destination_specialist: SpecialistAgent | None = None  # optional ADK implementation (ADK_ENABLED)
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep
    max_node_retries: int = 2
    backoff_seconds: float = 0.5

    @property
    def max_revisions(self) -> int:
        return self.settings.max_revisions

"""Builds the LangGraph dependencies from settings: real or demo data providers, the optional ADK specialist.

Flights and hotels come from the provider registry (DEMO until credentials exist). The caller owns the returned
`DataProviders` and must `await providers.aclose()` when the process shuts down.
"""

from __future__ import annotations

from app.agents.adapters.factory import build_destination_specialist
from app.agents.langgraph.deps import GraphDeps
from app.core.config import Settings
from app.llm import LLMGateway
from app.services.cache import JsonCache
from app.services.registry import DataProviders, build_data_providers
from app.services.websearch.base import WebSearchProvider


def build_graph_deps(settings: Settings, gateway: LLMGateway, cache: JsonCache,
                     web_search: WebSearchProvider | None = None) -> tuple[GraphDeps, DataProviders]:
    providers = build_data_providers(settings, cache)
    deps = GraphDeps(
        settings=settings, gateway=gateway, flights=providers.flights, hotels=providers.hotels,
        weather=providers.weather, discovery=providers.discovery, converter=providers.converter,
        web_search=web_search,
        destination_specialist=build_destination_specialist(settings),
    )
    return deps, providers

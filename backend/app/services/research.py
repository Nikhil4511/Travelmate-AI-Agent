"""Local-discovery research from the live web: tips, food, safety and transport, each hit with its source link.

These are SEARCH RESULTS, not verified facts and not reviews. The UI labels them that way and shows the source domain.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

from app.core.exceptions import ProviderError, ServiceUnavailable
from app.schemas.experiences import ResearchOut, ResearchTopic, WebHitOut
from app.services.websearch.base import WebSearchProvider

TOPICS = (
    ("Local tips and hidden gems", "{d} travel local tips hidden gems"),
    ("Food to try", "best local food to try in {d}"),
    ("Safety and common scams", "{d} tourist scams safety tips"),
    ("Getting around and costs", "{d} public transport for tourists costs"),
)
NOTE = "Web search results with source links. They are not verified and are not traveller reviews."


async def local_research(web: WebSearchProvider, destination: str, *, per_topic: int = 4) -> ResearchOut:
    async def one(title: str, template: str) -> ResearchTopic:
        try:
            result = await web.search(template.format(d=destination), max_results=per_topic)
        except ProviderError as exc:
            return ResearchTopic(title=title, hits=[], error=exc.message)
        return ResearchTopic(title=title, hits=[
            WebHitOut(title=h.title, url=h.url, snippet=h.snippet, domain=h.domain, provider=h.provider)
            for h in result.hits])

    topics = list(await asyncio.gather(*(one(t, q) for t, q in TOPICS)))
    if all(t.error for t in topics):
        raise ServiceUnavailable("Web search is not available right now. Try again later.")
    return ResearchOut(destination=destination, topics=topics, fetched_at=datetime.now(UTC), note=NOTE)

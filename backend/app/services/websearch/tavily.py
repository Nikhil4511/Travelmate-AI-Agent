"""Tavily search (needs TAVILY_API_KEY; free tier available). The key is sent as a bearer header, never in the URL."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from pydantic import SecretStr

from app.core.exceptions import ProviderSchemaError
from app.services.cache import JsonCache
from app.services.external import ExternalApiClient
from app.services.websearch.base import WebHit, WebSearchResult, clean_hit

URL = "https://api.tavily.com/search"
TTL_SECONDS = 24 * 3600


class TavilyWebSearch:
    name = "tavily"

    def __init__(self, client: ExternalApiClient, cache: JsonCache, api_key: SecretStr, *, url: str = URL) -> None:
        self._client, self._cache, self._key, self._url = client, cache, api_key, url

    async def search(self, query: str, *, max_results: int = 5) -> WebSearchResult:
        key = f"web:tavily:{max_results}:{query.strip().lower()}"
        hit = await self._cache.get(key)
        if hit is not None:
            rows, stored_at, cached = hit.value, hit.stored_at, True
        else:
            payload: Any = await self._client.post_body(
                self._url, json={"query": query, "max_results": max_results, "search_depth": "basic",
                                 "include_answer": False},
                headers={"Authorization": f"Bearer {self._key.get_secret_value()}"})
            rows = _rows(payload)
            stored_at, cached = await self._cache.set(key, rows, TTL_SECONDS), False
        hits = [WebHit.model_validate(r) for r in rows]
        return WebSearchResult(query=query, provider=self.name, hits=hits[:max_results],
                               fetched_at=datetime.fromtimestamp(stored_at, UTC), from_cache=cached)


def _rows(payload: Any) -> list[dict[str, Any]]:
    if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
        raise ProviderSchemaError()
    out: list[dict[str, Any]] = []
    for item in payload["results"]:
        if isinstance(item, dict):
            hit = clean_hit(item.get("title"), item.get("url"), item.get("content"), "tavily")
            if hit is not None:
                out.append(hit.model_dump())
    return out



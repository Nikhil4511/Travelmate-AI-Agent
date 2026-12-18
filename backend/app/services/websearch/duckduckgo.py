"""DuckDuckGo text search through the `ddgs` package (no API key).

`ddgs` scrapes DuckDuckGo: it is unofficial, can be rate limited, and may break without notice. It is used as the free
default and as the fallback behind Tavily. Failures raise a typed error; they never produce made-up results.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any

from app.core.exceptions import ProviderError, ProviderRateLimited
from app.core.logging import get_logger
from app.services.cache import JsonCache
from app.services.websearch.base import WebHit, WebSearchResult, clean_hit

logger = get_logger(__name__)
TTL_SECONDS = 24 * 3600
TIMEOUT_SECONDS = 15.0


def _search_sync(query: str, max_results: int) -> list[dict[str, Any]]:
    from ddgs import DDGS  # imported lazily: the package is optional until web search is enabled

    return list(DDGS(timeout=int(TIMEOUT_SECONDS)).text(query, max_results=max_results))


class DuckDuckGoWebSearch:
    name = "duckduckgo"

    def __init__(self, cache: JsonCache) -> None:
        self._cache = cache

    async def search(self, query: str, *, max_results: int = 5) -> WebSearchResult:
        key = f"web:ddg:{max_results}:{query.strip().lower()}"
        cached = await self._cache.get(key)
        if cached is not None:
            rows, stored_at, from_cache = cached.value, cached.stored_at, True
        else:
            try:
                raw = await asyncio.wait_for(asyncio.to_thread(_search_sync, query, max_results),
                                             timeout=TIMEOUT_SECONDS + 5)
            except ImportError:
                raise ProviderError("DuckDuckGo search is not installed (pip install ddgs).") from None
            except TimeoutError:
                raise ProviderError("DuckDuckGo search timed out.") from None
            except Exception as exc:  # noqa: BLE001 - the library raises assorted errors; map them, never echo them
                logger.warning("ddg_failed", error=type(exc).__name__)
                if "ratelimit" in type(exc).__name__.lower() or "202" in str(exc):
                    raise ProviderRateLimited() from None
                raise ProviderError("DuckDuckGo search failed.") from None
            rows = []
            for item in raw:
                hit = clean_hit(item.get("title"), item.get("href") or item.get("url"), item.get("body"),
                                self.name)
                if hit is not None:
                    rows.append(hit.model_dump())
            stored_at, from_cache = await self._cache.set(key, rows, TTL_SECONDS), False
        hits = [WebHit.model_validate(r) for r in rows]
        return WebSearchResult(query=query, provider=self.name, hits=hits[:max_results],
                               fetched_at=datetime.fromtimestamp(stored_at, UTC), from_cache=from_cache)

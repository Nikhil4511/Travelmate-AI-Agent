"""Web-search contract. Every hit carries its source URL: nothing from the web is shown without a link.

Web text is UNTRUSTED (anyone can publish a page that tries to instruct the model). It is only ever passed to a model
inside `untrusted(...)` and only ever rendered as plain text.
"""

from __future__ import annotations

from datetime import datetime
from typing import Protocol, runtime_checkable
from urllib.parse import urlsplit

from pydantic import BaseModel, Field

from app.core.exceptions import ProviderError
from app.core.logging import get_logger
from app.services.serpapi import safe_link

logger = get_logger(__name__)


class WebHit(BaseModel):
    title: str = Field(max_length=200)
    url: str = Field(max_length=2000)
    snippet: str = Field(max_length=700)
    provider: str

    @property
    def domain(self) -> str:
        return urlsplit(self.url).netloc.removeprefix("www.")


class WebSearchResult(BaseModel):
    query: str
    provider: str
    hits: list[WebHit]
    fetched_at: datetime
    from_cache: bool = False


@runtime_checkable
class WebSearchProvider(Protocol):
    name: str

    async def search(self, query: str, *, max_results: int = 5) -> WebSearchResult: ...


def clean_hit(title: object, url: object, snippet: object, provider: str) -> WebHit | None:
    """Drop hits without a plain http(s) link; trim and flatten text."""
    link = safe_link(url)
    if link is None:
        return None
    flat = " ".join(str(snippet or "").split())
    name = " ".join(str(title or "").split())
    if not name:
        return None
    return WebHit(title=name[:200], url=link, snippet=flat[:700], provider=provider)


class FallbackWebSearch:
    """Try the first provider, then the next one. If all fail the LAST error is raised: no invented results."""

    def __init__(self, providers: list[WebSearchProvider]) -> None:
        if not providers:
            raise ValueError("at least one web search provider is required")
        self._providers = providers
        self.name = "+".join(p.name for p in providers)

    async def search(self, query: str, *, max_results: int = 5) -> WebSearchResult:
        error: ProviderError | None = None
        for provider in self._providers:
            try:
                return await provider.search(query, max_results=max_results)
            except ProviderError as exc:
                logger.warning("web_search_provider_failed", provider=provider.name, error_code=exc.error_code)
                error = exc
        raise error or ProviderError()

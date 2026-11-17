"""Web search providers: parsing, caching, fallback, and that nothing is invented when providers fail."""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import SecretStr

from app.core.config import validate_settings
from app.core.exceptions import ConfigError, ProviderError
from app.services.cache import MemoryCache
from app.services.registry import build_web_search
from app.services.websearch import duckduckgo
from app.services.websearch.base import FallbackWebSearch, clean_hit
from app.services.websearch.duckduckgo import DuckDuckGoWebSearch
from app.services.websearch.tavily import TavilyWebSearch
from tests.unit.test_provider_layer import make_settings

TAVILY = {"results": [
    {"title": "Delhi metro fares", "url": "https://dmrc.example/fares", "content": "Fares start at  Rs 10\nand rise."},
    {"title": "No link", "url": "javascript:alert(1)", "content": "bad"},
    {"title": "", "url": "https://x.example", "content": "no title"}]}


class PostClient:
    def __init__(self, payload: Any = None, error: Exception | None = None) -> None:
        self.payload, self.error, self.calls = payload, error, []

    async def post_body(self, url: str, *, json: dict[str, Any], headers: dict[str, str] | None = None) -> Any:
        self.calls.append((url, json, headers))
        if self.error:
            raise self.error
        return self.payload


@pytest.mark.asyncio
async def test_tavily_parses_drops_bad_links_and_sends_key_as_header_only():
    client = PostClient(TAVILY)
    provider = TavilyWebSearch(client, MemoryCache(), SecretStr("tvly-secret"))  # type: ignore[arg-type]
    result = await provider.search("Delhi metro fare", max_results=5)
    assert [h.title for h in result.hits] == ["Delhi metro fares"]
    assert result.hits[0].snippet == "Fares start at Rs 10 and rise." and result.hits[0].domain == "dmrc.example"
    url, body, headers = client.calls[0]
    assert "tvly-secret" not in url and "tvly-secret" not in str(body)
    assert headers == {"Authorization": "Bearer tvly-secret"}
    assert "tvly-secret" not in result.model_dump_json()


@pytest.mark.asyncio
async def test_tavily_caches_and_marks_cached():
    client = PostClient(TAVILY)
    provider = TavilyWebSearch(client, MemoryCache(), SecretStr("k" * 10))  # type: ignore[arg-type]
    first = await provider.search("q")
    second = await provider.search("Q ")
    assert not first.from_cache and second.from_cache and len(client.calls) == 1


@pytest.mark.asyncio
async def test_tavily_rejects_unexpected_shape():
    provider = TavilyWebSearch(PostClient({"oops": 1}), MemoryCache(), SecretStr("k" * 10))  # type: ignore[arg-type]
    with pytest.raises(ProviderError):
        await provider.search("q")


@pytest.mark.asyncio
async def test_duckduckgo_maps_library_rows(monkeypatch: pytest.MonkeyPatch):
    rows = [{"title": "Cafe guide", "href": "https://blog.example/cafes", "body": "Best  cafes"},
            {"title": "Bad", "href": "ftp://nope", "body": "x"}]
    monkeypatch.setattr(duckduckgo, "_search_sync", lambda q, n: rows)
    provider = DuckDuckGoWebSearch(MemoryCache())
    result = await provider.search("cafes in Goa")
    assert [h.url for h in result.hits] == ["https://blog.example/cafes"] and result.provider == "duckduckgo"
    assert (await provider.search("cafes in goa")).from_cache


@pytest.mark.asyncio
async def test_duckduckgo_failure_raises_typed_error_without_leaking_details(monkeypatch: pytest.MonkeyPatch):
    def boom(q: str, n: int) -> list[dict[str, Any]]:
        raise RuntimeError("secret internal detail https://x?key=1")

    monkeypatch.setattr(duckduckgo, "_search_sync", boom)
    with pytest.raises(ProviderError) as info:
        await DuckDuckGoWebSearch(MemoryCache()).search("q")
    assert "secret" not in info.value.message


@pytest.mark.asyncio
async def test_fallback_uses_second_provider_and_never_invents_results():
    class Down:
        name = "down"

        async def search(self, query: str, *, max_results: int = 5) -> Any:
            raise ProviderError()

    class Up:
        name = "up"

        async def search(self, query: str, *, max_results: int = 5) -> Any:
            return "ok"

    assert await FallbackWebSearch([Down(), Up()]).search("q") == "ok"  # type: ignore[list-item]
    with pytest.raises(ProviderError):
        await FallbackWebSearch([Down(), Down()]).search("q")  # type: ignore[list-item]


def test_clean_hit_is_strict():
    assert clean_hit("T", "https://ok.example/p", "s", "x") is not None
    assert clean_hit("T", "javascript:1", "s", "x") is None and clean_hit("  ", "https://ok.example", "s", "x") is None


def test_registry_choices_and_validation():
    cache, client = MemoryCache(), PostClient()
    assert build_web_search(make_settings(web_search_provider="none"), cache, client) is None  # type: ignore[arg-type]
    auto_free = build_web_search(make_settings(), cache, client)  # type: ignore[arg-type]
    assert auto_free is not None and auto_free.name == "duckduckgo"
    keyed = build_web_search(make_settings(tavily_api_key="k" * 12), cache, client)  # type: ignore[arg-type]
    assert keyed is not None and keyed.name == "tavily+duckduckgo"
    with pytest.raises(ConfigError, match="TAVILY_API_KEY"):
        validate_settings(make_settings(web_search_provider="tavily"))

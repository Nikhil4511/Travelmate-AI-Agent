"""SerpApi Google Maps discovery: parsing, caching, partial failure, fallback to another provider."""

from datetime import UTC, datetime

import pytest
from pydantic import SecretStr

from app.core.exceptions import ProviderAuthError, ProviderError
from app.schemas.discovery import DiscoveryQuery, Place, PlaceCategory
from app.schemas.provider import Provenance, ResultStatus
from app.services.cache import MemoryCache
from app.services.discovery.serpapi_maps import FallbackDiscovery, SerpApiMapsDiscoveryProvider, parse_places

NOW = datetime.now(UTC)
ROW = {"title": "Fort Aguada", "place_id": "ChIJabc", "rating": 4.4, "website": "https://fort.example/",
       "gps_coordinates": {"latitude": 15.49, "longitude": 73.77}}


def test_parse_rating_scale_coordinates_dedupe_and_bad_rows():
    payload = {"local_results": [ROW, {**ROW, "title": "fort aguada"}, {"title": "No coords"},
                                 {**ROW, "title": "Bad site", "place_id": "x", "website": "javascript:alert(1)"},
                                 {**ROW, "title": "X" * 200}]}
    out = parse_places(payload, PlaceCategory.ATTRACTION, Provenance.LIVE, NOW, 10)
    assert [p.name for p in out] == ["Fort Aguada", "Bad site"]
    assert out[0].rating == 8.8 and out[0].place_id == "gm-ChIJabc" and out[0].url == "https://fort.example/"
    assert out[1].url is None and out[0].opens is None          # hours are never guessed


class Client:
    def __init__(self, fail_for: str | None = None, error: ProviderError | None = None):
        self.calls: list[str] = []
        self.fail_for, self.error = fail_for, error

    async def get_json(self, url, *, params=None):
        self.calls.append(params["q"])
        if self.fail_for and self.fail_for in params["q"]:
            raise self.error or ProviderError()
        assert "api_key" in params and params["engine"] == "google_maps"
        return {"local_results": [ROW]}


def provider(client):
    return SerpApiMapsDiscoveryProvider(client, MemoryCache(), SecretStr("k" * 64))


QUERY = DiscoveryQuery(destination="Goa, India", limit_per_category=3)


@pytest.mark.asyncio
async def test_one_search_per_category_then_served_from_cache():
    client = Client()
    p = provider(client)
    first = await p.search(QUERY)
    assert len(client.calls) == 5 and first.provenance is Provenance.LIVE and first.status is ResultStatus.OK
    assert {i.category for i in first.items} == set(PlaceCategory)
    second = await p.search(QUERY)
    assert len(client.calls) == 5 and second.provenance is Provenance.CACHED_LIVE


@pytest.mark.asyncio
async def test_one_failed_category_is_partial_but_all_failing_raises():
    partial = await provider(Client(fail_for="cafes")).search(QUERY)
    assert partial.status is ResultStatus.PARTIAL and PlaceCategory.CAFE not in {i.category for i in partial.items}
    with pytest.raises(ProviderAuthError):
        await provider(Client(fail_for="in ", error=ProviderAuthError())).search(QUERY)


class Stub:
    def __init__(self, name, items=None, error=None):
        self.name, self.items, self.error = name, items or [], error

    async def search(self, query):
        if self.error:
            raise self.error
        from app.schemas.provider import ProviderResult
        return ProviderResult[Place](status=ResultStatus.OK, provider=self.name, provenance=Provenance.LIVE,
                                     items=self.items)


@pytest.mark.asyncio
async def test_fallback_uses_next_provider_on_error_or_empty_and_raises_when_all_fail():
    place = parse_places({"local_results": [ROW]}, PlaceCategory.ATTRACTION, Provenance.LIVE, NOW, 1)
    ok = Stub("osm", place)
    assert (await FallbackDiscovery([Stub("maps", error=ProviderError()), ok]).search(QUERY)).provider == "osm"
    assert (await FallbackDiscovery([Stub("maps"), ok]).search(QUERY)).provider == "osm"
    assert (await FallbackDiscovery([Stub("maps", error=ProviderError()), Stub("osm", error=ProviderError())])
            .__class__([Stub("a")]).search(QUERY)).items == []
    with pytest.raises(ProviderError):
        await FallbackDiscovery([Stub("a", error=ProviderError()), Stub("b", error=ProviderError())]).search(QUERY)

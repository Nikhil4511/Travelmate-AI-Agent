"""OpenStreetMap places through Overpass, with the HTTP layer mocked at transport level (respx).

The Overpass payloads are TEST FIXTURES shaped like the documented Overpass JSON (`elements` with `type`, `id`, `lat`/`lon`
or `center`, and `tags`). The places in them are invented for the tests and never appear in production code. Whether the
real Overpass servers answer in this shape is checked by `scripts/live_provider_check.py` (needs internet access).
"""

from __future__ import annotations

from datetime import date

import httpx
import pytest
import respx

from app.agents.discovery import run_discovery_agent
from app.core.exceptions import ProviderError
from app.schemas.agents import TravelRequest
from app.schemas.discovery import DiscoveryQuery, PlaceCategory
from app.schemas.provider import Provenance, ResultStatus
from app.services.cache import MemoryCache
from app.services.discovery.osm import (
    ATTRIBUTION,
    OpenStreetMapDiscoveryProvider,
    build_query,
    classify,
)
from app.services.discovery.osm_hours import parse_opening_hours
from app.services.external import ExternalApiClient
from app.services.geocoding.base import GeoLocation

A, B = "https://overpass-a.example/api/interpreter", "https://overpass-b.example/api/interpreter"
CENTRE = GeoLocation(query="Testville", display_name="Testville, Exampleland", latitude=10.0, longitude=20.0,
                     provider="fake")


class FakeGeocoder:
    name = "fake"

    def __init__(self, location: GeoLocation | None = CENTRE) -> None:
        self.location, self.queries = location, []

    async def geocode(self, name: str) -> GeoLocation | None:
        self.queries.append(name)
        return self.location


def node(i: int, name: str, lat=10.001, lon=20.001, **tags):
    return {"type": "node", "id": i, "lat": lat, "lon": lon, "tags": {"name": name, **tags}}


def way(i: int, name: str, **tags):
    return {"type": "way", "id": i, "center": {"lat": 10.002, "lon": 20.002}, "tags": {"name": name, **tags}}


SAMPLE = {"version": 0.6, "generator": "Overpass API", "elements": [
    node(1, "Test Museum", tourism="museum", wikidata="Q1", opening_hours="Mo-Su 09:00-17:00",
         website="https://museum.example"),
    way(2, "Old Fort", historic="fort"),
    node(3, "Corner Bistro", amenity="restaurant", cuisine="local", opening_hours="12:00-22:00"),
    node(4, "Second Bistro", amenity="restaurant"),
    node(5, "Bean Counter", amenity="cafe", opening_hours="Mo-Fr 08:00-16:00"),            # weekday-specific: unknown
    node(6, "Grand Mall", shop="mall"),
    node(7, "Green Park", leisure="park"),
]}


def rig(*, endpoints=(A,), geocoder=None, radius=5000, retries=0):
    async def no_sleep(_: float) -> None:
        return None

    cache = MemoryCache()
    client = ExternalApiClient("overpass", user_agent="test", sleep=no_sleep, max_retries=retries)
    return OpenStreetMapDiscoveryProvider(client, geocoder or FakeGeocoder(), cache, endpoints=endpoints,
                                          radius_m=radius), cache


def query(**kw) -> DiscoveryQuery:
    return DiscoveryQuery(destination="Testville", **kw)


@respx.mock
async def test_returns_real_osm_places_with_provenance_attribution_and_resolved_location():
    route = respx.post(A).respond(200, json=SAMPLE)
    provider, _ = rig()
    result = await provider.search(query())

    assert result.status is ResultStatus.OK and result.provenance is Provenance.LIVE and result.is_live
    assert result.attribution == ATTRIBUTION and "OpenStreetMap" in ATTRIBUTION
    assert "Testville, Exampleland" in result.disclaimer and "no ratings or prices" in result.disclaimer
    by_name = {p.name: p for p in result.items}
    assert set(by_name) == {"Test Museum", "Old Fort", "Corner Bistro", "Second Bistro", "Bean Counter", "Grand Mall",
                            "Green Park"}
    museum, fort = by_name["Test Museum"], by_name["Old Fort"]
    assert museum.place_id == "osm-node-1" and fort.place_id == "osm-way-2"
    assert museum.category is PlaceCategory.ATTRACTION and by_name["Green Park"].category is PlaceCategory.EXPERIENCE
    assert (fort.latitude, fort.longitude) == (10.002, 20.002)                        # ways use their centre
    assert all(p.provider == "openstreetmap" and p.provenance is Provenance.LIVE for p in result.items)
    assert all(p.rating is None for p in result.items)                               # OSM has no ratings: never invented
    assert route.call_count == 1


@respx.mock
async def test_opening_hours_only_when_simple_otherwise_unknown_never_guessed():
    respx.post(A).respond(200, json=SAMPLE)
    provider, _ = rig()
    by_name = {p.name: p for p in (await provider.search(query())).items}
    assert (by_name["Test Museum"].opens, by_name["Test Museum"].closes) == ("09:00", "17:00")
    assert (by_name["Corner Bistro"].opens, by_name["Corner Bistro"].closes) == ("12:00", "22:00")
    assert (by_name["Bean Counter"].opens, by_name["Bean Counter"].closes) == (None, None)      # closed on weekends?
    assert (by_name["Old Fort"].opens, by_name["Old Fort"].closes) == (None, None)               # no tag at all


@pytest.mark.parametrize(("raw", "expected"), [
    ("09:00-18:00", ("09:00", "18:00")), ("Mo-Su 9:30-17:45", ("09:30", "17:45")), ("24/7", ("00:00", "23:59")),
    ("Mo-Fr 09:00-17:00", None), ("09:00-13:00,15:00-19:00", None), ("18:00-02:00", None), ("sunrise-sunset", None),
    ("Mo-Su 09:00-18:00; PH off", None), ("12:00-12:00", None), ("", None), (None, None), ("24:00-25:00", None),
])
def test_opening_hours_parser_is_conservative(raw, expected):
    assert parse_opening_hours(raw) == expected


@respx.mock
async def test_unsafe_or_odd_website_values_are_dropped_and_good_ones_kept():
    payload = {"elements": [
        node(1, "A Museum", tourism="museum", website="https://museum.example/visit"),
        node(2, "B Museum", tourism="museum", website="javascript:alert(1)"),
        node(3, "C Museum", tourism="museum", website="http://x y.example"),
        node(4, "D Museum", tourism="museum", website="https://ok.example/" + "a" * 300)]}
    respx.post(A).respond(200, json=payload)
    provider, _ = rig()
    urls = {p.name: p.url for p in (await provider.search(query())).items}
    assert urls == {"A Museum": "https://museum.example/visit", "B Museum": None, "C Museum": None, "D Museum": None}


@respx.mock
async def test_nameless_untyped_and_malformed_elements_are_skipped_without_failing_the_rest():
    payload = {"elements": [
        {"type": "node", "id": 1, "lat": 10, "lon": 20, "tags": {"tourism": "museum"}},          # no name
        node(2, "Unknown Thing", shop="hairdresser"),                                             # not a category we serve
        {"type": "node", "id": 3, "tags": {"name": "No Coordinates", "tourism": "museum"}},
        {"type": "node", "id": 4, "lat": "north", "lon": 20, "tags": {"name": "Bad Lat", "tourism": "museum"}},
        {"id": 5, "lat": 10, "lon": 20, "tags": {"name": "No Type", "tourism": "museum"}},
        node(6, "x" * 200, tourism="museum"),                                                     # absurdly long name
        node(7, "Good Museum", tourism="museum")]}
    respx.post(A).respond(200, json=payload)
    provider, _ = rig()
    assert [p.name for p in (await provider.search(query())).items] == ["Good Museum"]


@respx.mock
async def test_duplicates_keep_the_best_documented_entry_and_limits_apply_per_category():
    payload = {"elements": [
        node(1, "Twin Cafe", amenity="cafe"), node(2, "Twin Cafe", amenity="cafe", wikidata="Q9", opening_hours="08:00-18:00"),
        *[node(10 + i, f"Cafe {i}", amenity="cafe", cuisine="coffee") for i in range(6)]]}
    respx.post(A).respond(200, json=payload)
    provider, _ = rig()
    cafes = (await provider.search(query(categories=(PlaceCategory.CAFE,), limit_per_category=3))).items
    assert len(cafes) == 3
    twin = [p for p in cafes if p.name == "Twin Cafe"]
    assert len(twin) == 1 and twin[0].place_id == "osm-node-2"                        # the documented one wins the tie


@respx.mock
async def test_second_search_is_served_from_cache_with_the_original_fetch_time():
    route = respx.post(A).respond(200, json=SAMPLE)
    provider, _ = rig()
    first = await provider.search(query())
    second = await provider.search(query())
    assert route.call_count == 1 and second.provenance is Provenance.CACHED_LIVE
    assert all(p.provenance is Provenance.CACHED_LIVE for p in second.items)
    assert second.items[0].fetched_at == first.items[0].fetched_at
    assert second.attribution == ATTRIBUTION


@respx.mock
async def test_first_mirror_down_second_mirror_answers_from_the_same_osm_data():
    a = respx.post(A).respond(504)
    b = respx.post(B).respond(200, json=SAMPLE)
    provider, _ = rig(endpoints=(A, B))
    result = await provider.search(query())
    assert a.call_count == 1 and b.call_count == 1 and result.provenance is Provenance.LIVE and result.items


@respx.mock
async def test_a_partial_overpass_answer_with_a_runtime_remark_is_treated_as_a_failure():
    respx.post(A).respond(200, json={"elements": [node(1, "Half Museum", tourism="museum")],
                                     "remark": "runtime error: Query timed out in \"query\" at line 3 after 26 seconds."})
    respx.post(B).respond(200, json=SAMPLE)
    provider, _ = rig(endpoints=(A, B))
    names = {p.name for p in (await provider.search(query())).items}
    assert "Corner Bistro" in names                                                   # the complete answer was used


@respx.mock
async def test_all_mirrors_down_serves_the_stale_cache_labelled_or_fails_with_a_typed_error():
    respx.post(A).respond(503)
    respx.post(B).respond(503)
    provider, cache = rig(endpoints=(A, B))
    with pytest.raises(ProviderError):
        await provider.search(query())                                                # nothing cached: honest failure

    key = "osm:10.000,20.000:5000:attraction,cafe,experience,restaurant,shopping"
    await cache.set(key, SAMPLE, ttl_seconds=-1)                                      # an expired entry exists
    result = await provider.search(query())
    assert result.provenance is Provenance.CACHED_LIVE and "unreachable" in result.disclaimer and result.items


@respx.mock
async def test_unknown_destination_fails_cleanly_without_calling_overpass():
    route = respx.post(A).respond(200, json=SAMPLE)
    provider, _ = rig(geocoder=FakeGeocoder(location=None))
    result = await provider.search(query())
    assert result.status is ResultStatus.FAILED and "Testville" in result.error and route.call_count == 0


@respx.mock
async def test_no_places_found_is_partial_not_an_error():
    respx.post(A).respond(200, json={"elements": []})
    provider, _ = rig()
    result = await provider.search(query())
    assert result.status is ResultStatus.PARTIAL and result.items == []


@respx.mock
async def test_unexpected_response_shape_is_a_schema_error_and_is_not_cached():
    respx.post(A).respond(200, json={"nope": 1})
    provider, cache = rig()
    with pytest.raises(ProviderError) as exc:
        await provider.search(query())
    assert exc.value.error_code == "provider_schema_error"
    assert await cache.get("osm:10.000,20.000:5000:attraction,cafe,experience,restaurant,shopping") is None


@respx.mock
async def test_destination_text_never_reaches_the_overpass_query_so_it_cannot_inject_anything():
    route = respx.post(A).respond(200, json=SAMPLE)
    evil = 'x"];out;(node(around:1,0,0));//'
    geocoder = FakeGeocoder(GeoLocation(query=evil, display_name=evil, latitude=1.5, longitude=2.5, provider="fake"))
    provider, _ = rig(geocoder=geocoder)
    await provider.search(DiscoveryQuery(destination="Testville"))
    sent = route.calls.last.request.content.decode()
    assert "evil" not in sent and "x%22%5D" not in sent
    assert "around%3A5000%2C1.50000%2C2.50000" in sent                                 # only the numbers reach the query


def test_query_builder_uses_only_numbers_and_constants_and_limits_each_category():
    text = build_query(48.8566, 2.3522, 3000, (PlaceCategory.CAFE, PlaceCategory.ATTRACTION))
    assert text.startswith("[out:json][timeout:25];")
    assert text.count("out center tags 60;") == 2 and "(around:3000,48.85660,2.35220)" in text
    assert '["amenity"="cafe"]["name"]' in text and "restaurant" not in text


def test_classifier_maps_tags_to_categories():
    assert classify({"tourism": "viewpoint"}) is PlaceCategory.ATTRACTION
    assert classify({"historic": "castle"}) is PlaceCategory.ATTRACTION
    assert classify({"amenity": "marketplace"}) is PlaceCategory.SHOPPING
    assert classify({"tourism": "zoo"}) is PlaceCategory.EXPERIENCE
    assert classify({"amenity": "bank"}) is None


@respx.mock
async def test_discovery_agent_works_with_the_real_provider_and_notes_unknown_hours():
    respx.post(A).respond(200, json=SAMPLE)
    provider, _ = rig()
    request = TravelRequest(destination="Testville", origin="Delhi", start_date=date(2026, 12, 1),
                            end_date=date(2026, 12, 3))
    result = await run_discovery_agent(provider, request)
    assert result.ok and result.data.attribution == ATTRIBUTION and result.data.provenance is Provenance.LIVE
    assert result.data.centroid is not None and any("unknown opening hours" in n for n in result.data.notes)
    assert not any(isinstance(w, str) and "sample" in w.lower() for w in result.warnings)


@respx.mock
async def test_overpass_calls_use_the_configured_user_agent():
    route = respx.post(A).respond(200, json=SAMPLE)
    provider, _ = rig()
    await provider.search(query())
    assert route.calls.last.request.headers["user-agent"] == "test"
    assert isinstance(httpx.Request("GET", "https://x.example"), httpx.Request)

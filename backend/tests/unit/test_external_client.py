"""The shared HTTP client and the cache: timeouts, retries, rate limits, size caps, spacing, stale-if-error.

All HTTP is mocked at the transport level (respx), so no network is used and every failure mode is deterministic.
"""

from __future__ import annotations

import httpx
import pytest
import respx

from app.core.exceptions import (
    ProviderAuthError,
    ProviderError,
    ProviderRateLimited,
    ProviderSchemaError,
    ProviderTimeout,
)
from app.services.cache import MemoryCache
from app.services.external import ExternalApiClient

URL = "https://api.example.test/v1/data"


class Sleeper:
    def __init__(self) -> None:
        self.calls: list[float] = []

    async def __call__(self, seconds: float) -> None:
        self.calls.append(seconds)


def make(sleeper: Sleeper, **kw) -> ExternalApiClient:
    return ExternalApiClient("test", user_agent="TravelMateAI-test/1.0", sleep=sleeper, **kw)


@respx.mock
async def test_success_returns_parsed_json_and_sends_the_user_agent():
    route = respx.get(URL).respond(200, json={"ok": True})
    assert await make(Sleeper()).get_json(URL, params={"a": 1}) == {"ok": True}
    assert route.calls.last.request.headers["user-agent"] == "TravelMateAI-test/1.0"


@respx.mock
async def test_transient_5xx_is_retried_with_exponential_backoff_then_succeeds():
    route = respx.get(URL).mock(side_effect=[httpx.Response(503), httpx.Response(502), httpx.Response(200, json={"n": 1})])
    sleeper = Sleeper()
    assert await make(sleeper, max_retries=2, backoff_seconds=0.5).get_json(URL) == {"n": 1}
    assert route.call_count == 3 and sleeper.calls == [0.5, 1.0]


@respx.mock
async def test_gives_up_after_the_retry_budget_with_a_typed_error():
    route = respx.get(URL).respond(503)
    with pytest.raises(ProviderError) as exc:
        await make(Sleeper(), max_retries=2).get_json(URL)
    assert route.call_count == 3 and exc.value.error_code == "provider_error"


@respx.mock
async def test_rate_limit_honours_retry_after_but_caps_it():
    respx.get(URL).mock(side_effect=[httpx.Response(429, headers={"Retry-After": "3"}),
                                     httpx.Response(429, headers={"Retry-After": "9999"}),
                                     httpx.Response(200, json={})])
    sleeper = Sleeper()
    await make(sleeper, max_retries=2).get_json(URL)
    assert sleeper.calls == [3.0, 10.0]


@respx.mock
async def test_persistent_rate_limit_raises_provider_rate_limited():
    respx.get(URL).respond(429)
    with pytest.raises(ProviderRateLimited):
        await make(Sleeper(), max_retries=1).get_json(URL)


@respx.mock
async def test_timeouts_are_retried_then_raise_provider_timeout():
    route = respx.get(URL).mock(side_effect=httpx.ReadTimeout("slow"))
    with pytest.raises(ProviderTimeout) as exc:
        await make(Sleeper(), max_retries=2).get_json(URL)
    assert route.call_count == 3 and exc.value.error_code == "provider_timeout"


@respx.mock
async def test_connection_errors_are_transient_and_retried():
    route = respx.get(URL).mock(side_effect=[httpx.ConnectError("down"), httpx.Response(200, json={"v": 2})])
    assert await make(Sleeper(), max_retries=1).get_json(URL) == {"v": 2}
    assert route.call_count == 2


@respx.mock
@pytest.mark.parametrize("status", [400, 404, 422])
async def test_client_errors_are_not_retried(status):
    route = respx.get(URL).respond(status, json={"reason": "bad parameter: key=SECRET-VALUE"})
    with pytest.raises(ProviderError) as exc:
        await make(Sleeper(), max_retries=3).get_json(URL, params={"key": "SECRET-VALUE"})
    assert route.call_count == 1
    assert "SECRET-VALUE" not in str(exc.value) and "bad parameter" not in str(exc.value)   # upstream text never leaks


@respx.mock
@pytest.mark.parametrize("status", [401, 403])
async def test_auth_failures_are_typed_and_not_retried(status):
    route = respx.get(URL).respond(status)
    with pytest.raises(ProviderAuthError):
        await make(Sleeper(), max_retries=3).get_json(URL)
    assert route.call_count == 1


@respx.mock
async def test_invalid_json_is_a_schema_error():
    respx.get(URL).respond(200, content=b"<html>maintenance</html>")
    with pytest.raises(ProviderSchemaError):
        await make(Sleeper()).get_json(URL)


@respx.mock
async def test_oversized_responses_are_rejected():
    respx.get(URL).respond(200, content=b"[" + b"1," * 5000 + b"1]")
    with pytest.raises(ProviderSchemaError):
        await make(Sleeper(), max_response_bytes=1000).get_json(URL)


@respx.mock
async def test_post_sends_form_data():
    route = respx.post(URL).respond(200, json={"elements": []})
    await make(Sleeper()).post_json(URL, data={"data": "[out:json];"})
    assert route.calls.last.request.content == b"data=%5Bout%3Ajson%5D%3B"


@respx.mock
async def test_minimum_interval_spaces_consecutive_calls():
    respx.get(URL).respond(200, json={})
    now = [100.0]
    sleeper = Sleeper()

    async def sleep(seconds: float) -> None:
        sleeper.calls.append(seconds)
        now[0] += seconds

    client = ExternalApiClient("nominatim", user_agent="t", sleep=sleep, clock=lambda: now[0], min_interval_seconds=1.0)
    await client.get_json(URL)
    await client.get_json(URL)
    assert sleeper.calls == [pytest.approx(1.0)]          # the first call is free; the second waits the full second


# ------------------------------------------------------------------ cache
async def test_memory_cache_expires_and_serves_stale_only_on_request():
    now = [1000.0]
    cache = MemoryCache(clock=lambda: now[0])
    await cache.set("k", {"a": 1}, ttl_seconds=60)
    hit = await cache.get("k")
    assert hit is not None and hit.fresh and hit.value == {"a": 1} and hit.stored_at == 1000.0
    now[0] += 61
    assert await cache.get("k") is None                              # expired: invisible by default
    stale = await cache.get("k", stale_ok=True)
    assert stale is not None and not stale.fresh and stale.value == {"a": 1}
    now[0] += 8 * 24 * 3600
    assert await cache.get("k", stale_ok=True) is None               # too old even for stale-if-error


async def test_memory_cache_is_size_capped_and_keeps_none_values():
    cache = MemoryCache(max_entries=2)
    for key in ("a", "b", "c"):
        await cache.set(key, key, 60)
    assert await cache.get("a") is None and (await cache.get("c")).value == "c"
    await cache.set("none", None, 60)
    hit = await cache.get("none")
    assert hit is not None and hit.value is None                    # a cached "no result" is still a hit

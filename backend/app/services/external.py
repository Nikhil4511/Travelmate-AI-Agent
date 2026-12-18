"""One hardened HTTP client for every external data API (weather, geocoding, places, later flights and hotels).

- Hard timeouts, bounded retries with exponential backoff (transient failures only), `Retry-After` honoured to a cap.
- A response size cap, so a misbehaving server cannot exhaust memory.
- A minimum interval between calls per client (Nominatim allows 1 request per second) and a concurrency limit.
- Typed errors only. Upstream error text can contain request details, so it is logged but never put in a message.
- No credentials are ever written to logs: callers pass them as headers/params and only the host and status are logged.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Awaitable, Callable, Mapping
from typing import Any
from urllib.parse import urlsplit

import httpx

from app.core.exceptions import (
    ProviderAuthError,
    ProviderError,
    ProviderRateLimited,
    ProviderSchemaError,
    ProviderTimeout,
)
from app.core.logging import get_logger

logger = get_logger(__name__)

MAX_RETRY_AFTER_SECONDS = 10.0
_RETRYABLE_STATUS = {500, 502, 503, 504}


class TransientProviderError(ProviderError):
    """A 5xx or network failure worth retrying. Same public error code as ProviderError."""


class ExternalApiClient:
    def __init__(
        self,
        name: str,
        *,
        user_agent: str,
        timeout_seconds: float = 10.0,
        max_retries: int = 2,
        backoff_seconds: float = 0.5,
        max_response_bytes: int = 2_000_000,
        min_interval_seconds: float = 0.0,
        max_concurrency: int = 4,
        client: httpx.AsyncClient | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.name = name
        self._retries = max_retries
        self._backoff = backoff_seconds
        self._max_bytes = max_response_bytes
        self._min_interval = min_interval_seconds
        self._sleep = sleep
        self._clock = clock
        self._gate = asyncio.Semaphore(max_concurrency)
        self._spacing = asyncio.Lock()
        self._last_call = float("-inf")
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(
            timeout=httpx.Timeout(timeout_seconds, connect=min(5.0, timeout_seconds)),
            headers={"User-Agent": user_agent, "Accept": "application/json"},
            follow_redirects=False,
        )
        self._user_agent = user_agent

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def get_json(self, url: str, *, params: Mapping[str, Any] | None = None,
                       headers: Mapping[str, str] | None = None) -> Any:
        return await self._request("GET", url, params=params, headers=headers)

    async def post_json(self, url: str, *, data: Mapping[str, str]) -> Any:
        return await self._request("POST", url, data=data)

    async def post_body(self, url: str, *, json: Mapping[str, Any], headers: Mapping[str, str] | None = None) -> Any:
        """POST a JSON body with extra headers (for APIs that take a bearer token, e.g. Tavily)."""
        return await self._request("POST", url, json_body=json, headers=headers)

    async def _throttle(self) -> None:
        if self._min_interval <= 0:
            return
        async with self._spacing:
            wait = self._last_call + self._min_interval - self._clock()
            if wait > 0:
                await self._sleep(wait)
            self._last_call = self._clock()

    async def _request(self, method: str, url: str, *, params: Mapping[str, Any] | None = None,
                       data: Mapping[str, str] | None = None, json_body: Mapping[str, Any] | None = None,
                       headers: Mapping[str, str] | None = None) -> Any:
        host = urlsplit(url).netloc
        last: ProviderError | None = None
        for attempt in range(self._retries + 1):
            if attempt:
                await self._sleep(self._delay(attempt, last))
            try:
                async with self._gate:
                    await self._throttle()
                    return await self._once(method, url, params, data, host, json_body, headers)
            except (ProviderTimeout, ProviderRateLimited, TransientProviderError) as exc:
                last = exc
        final = last or ProviderError()
        logger.warning("external_api_gave_up", api=self.name, host=host, error_code=final.error_code,
                       attempts=self._retries + 1)
        raise final

    def _delay(self, attempt: int, previous: ProviderError | None) -> float:
        hinted = (previous.details or {}).get("retry_after_seconds") if previous else None
        if isinstance(hinted, int | float):
            return float(min(max(hinted, 0.0), MAX_RETRY_AFTER_SECONDS))
        return float(self._backoff * 2 ** (attempt - 1))

    async def _once(self, method: str, url: str, params: Mapping[str, Any] | None,
                    data: Mapping[str, str] | None, host: str, json_body: Mapping[str, Any] | None = None,
                    headers: Mapping[str, str] | None = None) -> Any:
        try:
            async with self._client.stream(method, url, params=params, data=data, json=json_body,
                                           headers=headers) as response:
                status = response.status_code
                if status == 429:
                    raise ProviderRateLimited(details={"retry_after_seconds": _retry_after(response)})
                if status in (401, 403):
                    logger.error("external_api_refused", api=self.name, host=host, status=status)
                    raise ProviderAuthError()
                if status in _RETRYABLE_STATUS:
                    raise TransientProviderError()
                if status >= 400:
                    logger.warning("external_api_rejected", api=self.name, host=host, status=status)
                    raise ProviderError("An external data provider rejected the request.")
                body = bytearray()
                async for chunk in response.aiter_bytes():
                    body.extend(chunk)
                    if len(body) > self._max_bytes:
                        raise ProviderSchemaError("An external data provider returned too much data.")
        except httpx.TimeoutException:
            raise ProviderTimeout() from None
        except httpx.TransportError as exc:
            logger.warning("external_api_transport_error", api=self.name, host=host, error=type(exc).__name__)
            raise TransientProviderError() from None
        try:
            return json.loads(bytes(body))
        except ValueError:
            raise ProviderSchemaError() from None


def _retry_after(response: httpx.Response) -> float | None:
    raw = response.headers.get("Retry-After", "")
    try:
        return max(float(raw), 0.0)
    except ValueError:
        return None

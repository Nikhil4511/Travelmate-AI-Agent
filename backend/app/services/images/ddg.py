"""Destination pictures from DuckDuckGo image search (`ddgs`, no key). Used when Wikipedia has no suitable picture.

Unofficial and best effort: results are cached for a week and any failure just means "no picture". Each picture links
to the page it came from so the traveller can check the source. Only https images are accepted."""

from __future__ import annotations

import asyncio
import ipaddress
import socket
from typing import Any
from urllib.parse import urlsplit

import httpx

from app.core.exceptions import ProviderError
from app.core.logging import get_logger
from app.services.cache import JsonCache
from app.services.images.wikipedia import PlaceImage

logger = get_logger(__name__)
TTL_SECONDS = 7 * 24 * 3600
TIMEOUT_SECONDS = 15.0


def _search_sync(query: str, max_results: int) -> list[dict[str, Any]]:
    from ddgs import DDGS

    return list(DDGS(timeout=int(TIMEOUT_SECONDS)).images(query, max_results=max_results, safesearch="on",
                                                          size="Large", layout="Wide"))


def parse_rows(name: str, rows: list[dict[str, Any]]) -> list[PlaceImage]:
    out = []
    for r in rows:
        image, page = r.get("image"), r.get("url")
        if not (isinstance(image, str) and isinstance(page, str)):
            continue
        if urlsplit(image).scheme != "https" or urlsplit(page).scheme not in ("http", "https"):
            continue
        host = urlsplit(page).netloc.removeprefix("www.")[:60]
        out.append(PlaceImage(name=name[:120], image_url=image, page_url=page, caption=str(r.get("title") or "")[:160],
                              credit=f"Image found via DuckDuckGo, from {host}"))
    return out


async def _public_host(host: str) -> bool:
    """True when the host resolves only to public addresses (never fetch loopback, private or link-local targets)."""
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    except OSError:
        return False
    return bool(infos) and all(ipaddress.ip_address(i[4][0]).is_global for i in infos)


async def usable(image_url: str) -> bool:
    """A picture is shown only if it really loads: sites that block hotlinking would give a broken image."""
    host = urlsplit(image_url).hostname or ""
    if not host or not await _public_host(host):
        return False
    try:
        async with httpx.AsyncClient(timeout=4.0, follow_redirects=False,
                                     headers={"User-Agent": "TravelMate/1.0", "Range": "bytes=0-1023"}) as client:
            res = await client.get(image_url)
    except httpx.HTTPError:
        return False
    return res.status_code in (200, 206) and res.headers.get("content-type", "").startswith("image/")


class DuckDuckGoImages:
    def __init__(self, cache: JsonCache) -> None:
        self._cache = cache

    async def search(self, name: str, query: str, *, count: int = 1) -> list[PlaceImage]:
        key = f"img:ddg:{count}:{query.strip().lower()}"
        hit = await self._cache.get(key)
        if hit is not None:
            return parse_rows(name, hit.value)[:count]
        try:
            rows = await asyncio.wait_for(asyncio.to_thread(_search_sync, query, count + 4), TIMEOUT_SECONDS + 5)
        except (ImportError, TimeoutError, ProviderError):
            return []
        except Exception as exc:  # noqa: BLE001 - library raises assorted errors; a missing picture is acceptable
            logger.warning("ddg_images_failed", error=type(exc).__name__)
            return []
        candidates = [r for r in parse_rows(name, rows)][:8]
        checks = await asyncio.gather(*(usable(c.image_url) for c in candidates))
        good = [c for c, ok in zip(candidates, checks, strict=True) if ok]
        keep = [r for r in rows if r.get("image") in {c.image_url for c in good}]
        await self._cache.set(key, keep, TTL_SECONDS)
        return good[:count]

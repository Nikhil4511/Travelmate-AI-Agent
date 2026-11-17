"""Destination pictures from Wikipedia's public summary API (no key). Each picture links to its Wikipedia page, where
the author and licence are listed. People are skipped: this is for places, never photos of individuals."""

from __future__ import annotations

import asyncio
import re
from typing import Any
from urllib.parse import quote, urlsplit

from pydantic import BaseModel

from app.core.exceptions import ProviderError
from app.services.cache import JsonCache
from app.services.external import ExternalApiClient

SUMMARY = "https://en.wikipedia.org/api/rest_v1/page/summary/"
TTL_SECONDS = 7 * 24 * 3600
IMAGE_HOST = "upload.wikimedia.org"
_PERSON = re.compile(r"\b(born|actor|actress|singer|politician|footballer|cricketer|writer|painter|died)\b", re.I)


class PlaceImage(BaseModel):
    name: str
    image_url: str
    page_url: str
    caption: str = ""
    credit: str = "Wikipedia (author and licence are listed on the linked page)"


def _parse(name: str, payload: Any) -> PlaceImage | None:
    if not isinstance(payload, dict) or payload.get("type") != "standard":
        return None
    description = str(payload.get("description") or "")
    if _PERSON.search(description):
        return None
    thumb = payload.get("thumbnail")
    page = ((payload.get("content_urls") or {}).get("desktop") or {}).get("page")
    src = thumb.get("source") if isinstance(thumb, dict) else None
    if not isinstance(src, str) or not isinstance(page, str):
        return None
    if urlsplit(src).scheme != "https" or urlsplit(src).netloc != IMAGE_HOST or not page.startswith("https://"):
        return None
    return PlaceImage(name=name[:120], image_url=src, page_url=page, caption=description[:160])


class WikipediaImages:
    def __init__(self, client: ExternalApiClient, cache: JsonCache) -> None:
        self._client, self._cache = client, cache

    async def _one(self, name: str) -> PlaceImage | None:
        key = f"img:wiki:{name.strip().lower()}"
        hit = await self._cache.get(key)
        if hit is not None:
            return _parse(name, hit.value) if hit.value else None
        title = quote(name.strip().replace(" ", "_"), safe="")
        try:
            payload = await self._client.get_json(SUMMARY + title)
        except ProviderError:
            return None
        image = _parse(name, payload)
        await self._cache.set(key, payload if image else {}, TTL_SECONDS)
        return image

    async def images(self, names: list[str], *, limit: int = 6) -> list[PlaceImage]:
        unique = list({n.strip().lower(): n.strip() for n in reversed(names) if n.strip()}.values())[::-1][:limit]
        found = await asyncio.gather(*(self._one(n) for n in unique))
        return [i for i in found if i is not None]

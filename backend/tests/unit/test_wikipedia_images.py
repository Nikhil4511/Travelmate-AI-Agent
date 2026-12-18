import pytest

from app.services.cache import MemoryCache
from app.services.images.wikipedia import WikipediaImages, _parse

GOOD = {"type": "standard", "description": "City in Portugal", "thumbnail": {"source": "https://upload.wikimedia.org/a.jpg"},
        "content_urls": {"desktop": {"page": "https://en.wikipedia.org/wiki/Lisbon"}}}


class Client:
    def __init__(self, payloads):
        self.payloads, self.calls = payloads, []

    async def get_json(self, url, *, params=None):
        self.calls.append(url)
        from app.core.exceptions import ProviderError
        p = self.payloads.get(url.rsplit("/", 1)[1])
        if p is None:
            raise ProviderError()
        return p


def test_parse_rejects_people_wrong_hosts_and_missing_images():
    assert _parse("Lisbon", GOOD).page_url.endswith("/Lisbon")
    assert _parse("X", {**GOOD, "description": "Portuguese footballer, born 1985"}) is None
    assert _parse("X", {**GOOD, "thumbnail": {"source": "https://evil.example/a.jpg"}}) is None
    assert _parse("X", {**GOOD, "thumbnail": {"source": "http://upload.wikimedia.org/a.jpg"}}) is None
    assert _parse("X", {"type": "disambiguation"}) is None
    assert _parse("X", {**GOOD, "thumbnail": None}) is None


@pytest.mark.asyncio
async def test_images_skip_failures_dedupe_and_cache():
    client = Client({"Lisbon": GOOD})
    svc = WikipediaImages(client, MemoryCache())  # type: ignore[arg-type]
    out = await svc.images(["Lisbon", "lisbon ", "Nowhere", " "])
    assert [i.name for i in out] == ["Lisbon"] and len(client.calls) == 2
    await svc.images(["Lisbon"])
    assert len(client.calls) == 2                      # served from cache


def test_thumbnail_is_upscaled_and_the_small_one_kept_as_fallback() -> None:
    from app.services.images.wikipedia import _parse

    payload = {"type": "standard", "description": "State in India",
               "thumbnail": {"source": "https://upload.wikimedia.org/wikipedia/commons/thumb/a/ab/Goa.jpg/320px-Goa.jpg"},
               "content_urls": {"desktop": {"page": "https://en.wikipedia.org/wiki/Goa"}}}
    img = _parse("Goa", payload)
    assert img is not None and "/960px-Goa.jpg" in img.image_url and "/320px-Goa.jpg" in img.fallback_url

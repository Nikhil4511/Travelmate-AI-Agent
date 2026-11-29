from app.services.images.ddg import parse_rows


def test_only_https_images_with_a_page_are_kept() -> None:
    rows = [{"image": "https://a.com/x.jpg", "url": "https://www.a.com/p", "title": "Goa"},
            {"image": "http://a.com/x.jpg", "url": "https://a.com/p"}, {"image": "https://a.com/y.jpg"}]
    got = parse_rows("Goa", rows)
    assert len(got) == 1 and got[0].credit == "Image found via DuckDuckGo, from a.com"


def test_catalogue_has_valid_unique_slugs() -> None:
    from app.services.destinations import CATALOGUE

    assert len({d.slug for d in CATALOGUE}) == len(CATALOGUE) and all(d.highlights for d in CATALOGUE)


async def test_only_pictures_that_really_load_are_kept(monkeypatch) -> None:
    from app.services.cache import MemoryCache
    from app.services.images import ddg

    rows = [{"image": "https://blocked.example/a.jpg", "url": "https://blocked.example/p"},
            {"image": "https://ok.example/b.jpg", "url": "https://ok.example/p", "title": "Goa"}]
    monkeypatch.setattr(ddg, "_search_sync", lambda q, n: rows)

    async def fake_usable(url: str) -> bool:
        return "ok.example" in url

    monkeypatch.setattr(ddg, "usable", fake_usable)
    got = await ddg.DuckDuckGoImages(MemoryCache()).search("Goa", "Goa India travel", count=1)
    assert [g.image_url for g in got] == ["https://ok.example/b.jpg"]


async def test_private_hosts_are_never_fetched() -> None:
    from app.services.images.ddg import usable

    assert await usable("https://127.0.0.1/x.jpg") is False
    assert await usable("https://localhost/x.jpg") is False

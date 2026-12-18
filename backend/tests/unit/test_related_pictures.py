import pytest

from app.services.destinations import about, related_picture
from app.services.images.wikipedia import PlaceImage


def img(**kw):
    base = dict(name="x", image_url="https://upload.wikimedia.org/a.jpg", page_url="https://en.wikipedia.org/wiki/X")
    return PlaceImage(**{**base, **kw})


def test_a_picture_must_be_about_the_destination() -> None:
    assert about(img(context="Palolem is a beach town in Goa, India"), "Goa")
    assert about(img(caption="Palolem beach, Goa"), "goa")
    assert not about(img(caption="Visual Studio Code editor screenshot", page_url="https://example.com/code"), "Goa")
    assert not about(img(), "")


class Wiki:
    def __init__(self, found):
        self.found = found

    async def one(self, title):
        return self.found


class Ddg:
    def __init__(self, rows):
        self.rows, self.queries = rows, []

    async def search(self, name, query, *, count=1):
        self.queries.append(query)
        return self.rows


@pytest.mark.asyncio
async def test_unrelated_wikipedia_page_is_ignored_and_web_images_are_filtered() -> None:
    wiki = Wiki(img(context="Old town: a district of Prague"))
    ddg = Ddg([img(caption="VS Code on a laptop"), img(caption="Old town viewpoint in Goa", image_url="https://x.com/g.jpg")])
    found = await related_picture(wiki, ddg, "Old town viewpoints", "Goa")
    assert found is not None and "Goa" in found.caption


@pytest.mark.asyncio
async def test_nothing_related_means_no_picture() -> None:
    assert await related_picture(Wiki(None), Ddg([img(caption="VS Code")]), "Old town", "Goa") is None
    assert await related_picture(Wiki(None), None, "Old town", "Goa") is None


@pytest.mark.asyncio
async def test_a_hint_skips_wikipedia_and_goes_into_the_search() -> None:
    ddg = Ddg([img(caption="Goa monsoon rain")])
    wiki = Wiki(img(context="Goa"))
    found = await related_picture(wiki, ddg, "Goa", "Goa", "monsoon")
    assert found is not None and ddg.queries == ["Goa monsoon India"]

from app.services.images.wikipedia import PlaceImage


class _Wiki:
    async def one(self, name):
        return PlaceImage(name=name, image_url="https://upload.wikimedia.org/x.jpg", page_url="https://en.wikipedia.org/wiki/x") \
            if name != "Hampi" else None


class _Ddg:
    async def search(self, name, query, *, count=1):
        return [PlaceImage(name=name, image_url="https://img.example.com/h.jpg", page_url="https://example.com/p",
                           credit="Image found via DuckDuckGo, from example.com")]


async def test_catalogue_is_public_and_all_indian(api):
    api.app.state.images, api.app.state.ddg_images = _Wiki(), _Ddg()
    res = await api.client.get("/destinations")
    assert res.status_code == 200
    cards = res.json()
    assert len(cards) >= 10 and all(c["image"] for c in cards)
    assert next(c for c in cards if c["slug"] == "hampi")["image"]["credit"].startswith("Image found via DuckDuckGo")


async def test_pictures_for_unknown_slug_is_empty(api):
    api.app.state.images, api.app.state.ddg_images = _Wiki(), _Ddg()
    assert (await api.client.get("/destinations/pictures", params={"slug": "nope"})).json() == []
    assert len((await api.client.get("/destinations/pictures", params={"slug": "goa"})).json()) == 3

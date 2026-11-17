"""Traveller experiences (real user posts) and the web-research endpoint."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest

from app.core.exceptions import ProviderError
from app.services.websearch.base import WebHit, WebSearchResult

pytestmark = pytest.mark.integration

POST = {"destination": "Goa, India", "title": "Quiet beaches in the south", "visited_on": "2026-02",
        "body": "We skipped the crowded north and stayed near Palolem. Mornings were calm and the food was great.",
        "rating": 5}


class FakeWeb:
    name = "fake"

    def __init__(self, fail: bool = False) -> None:
        self.fail, self.queries = fail, []

    async def search(self, query: str, *, max_results: int = 5) -> WebSearchResult:
        self.queries.append(query)
        if self.fail:
            raise ProviderError()
        hit = WebHit(title="Goa guide", url="https://guide.example/goa", snippet="Tips", provider="fake")
        return WebSearchResult(query=query, provider="fake", hits=[hit], fetched_at=datetime.now(UTC))


async def test_post_list_by_city_and_author_is_display_name_not_email(api):
    h = await api.signed_in("rita@example.com")
    await api.client.patch("/auth/me", json={"display_name": "Rita"}, headers=h)
    created = await api.client.post("/experiences", json=POST, headers=h)
    assert created.status_code == 201, created.text
    assert created.json()["mine"] is True and "rita@example.com" not in created.text
    for query in ("goa", "Goa, India", "  GOA "):
        listed = await api.client.get("/experiences", params={"destination": query}, headers=h)
        assert [e["title"] for e in listed.json()] == ["Quiet beaches in the south"], query
    assert (await api.client.get("/experiences", params={"destination": "Paris"}, headers=h)).json() == []


async def test_other_users_see_posts_but_cannot_delete_them(api):
    owner = await api.signed_in("owner@example.com")
    other = await api.signed_in("other@example.com")
    exp_id = (await api.client.post("/experiences", json=POST, headers=owner)).json()["id"]
    seen = (await api.client.get("/experiences", params={"destination": "Goa"}, headers=other)).json()
    assert len(seen) == 1 and seen[0]["mine"] is False and "owner@example.com" not in str(seen)
    assert (await api.client.delete(f"/experiences/{exp_id}", headers=other)).status_code == 404
    assert (await api.client.get("/experiences/mine", headers=other)).json() == []
    assert (await api.client.delete(f"/experiences/{exp_id}", headers=owner)).status_code == 204
    assert (await api.client.get("/experiences", params={"destination": "Goa"}, headers=owner)).json() == []


@pytest.mark.parametrize("change", [
    {"body": "too short"}, {"rating": 0}, {"rating": 6}, {"title": "  "}, {"visited_on": "March 2026"},
    {"body": "x" * 20 + "\x00 hidden nul byte"}, {"body": "a‮b reversed text that is long enough"},
    {"unexpected": "field"}])
async def test_bad_posts_are_rejected(api, change: dict[str, Any]):
    h = await api.signed_in()
    res = await api.client.post("/experiences", json={**POST, **change}, headers=h)
    assert res.status_code == 422, (change, res.text)


async def test_every_route_needs_login(api):
    assert (await api.client.get("/experiences", params={"destination": "Goa"})).status_code == 401
    assert (await api.client.post("/experiences", json=POST)).status_code == 401
    assert (await api.client.get("/experiences/mine")).status_code == 401
    assert (await api.client.get("/research/local", params={"destination": "Goa"})).status_code == 401


async def test_posting_is_rate_limited(api):
    h = await api.signed_in()
    codes = [(await api.client.post("/experiences", json=POST, headers=h)).status_code for _ in range(11)]
    assert codes[:10] == [201] * 10 and codes[10] == 429


async def test_local_research_returns_four_sourced_topics(api):
    h = await api.signed_in()
    fake = FakeWeb()
    api.app.state.web_search = fake
    res = await api.client.get("/research/local", params={"destination": "Goa"}, headers=h)
    assert res.status_code == 200, res.text
    body = res.json()
    assert len(body["topics"]) == 4 and len(fake.queries) == 4
    assert body["topics"][0]["hits"][0]["url"] == "https://guide.example/goa" and "not verified" in body["note"]


async def test_local_research_fails_honestly_when_search_is_down_or_off(api):
    h = await api.signed_in()
    api.app.state.web_search = FakeWeb(fail=True)
    assert (await api.client.get("/research/local", params={"destination": "Goa"}, headers=h)).status_code == 503
    api.app.state.web_search = None
    assert (await api.client.get("/research/local", params={"destination": "Goa"}, headers=h)).status_code == 503


async def test_place_images_need_login_and_use_the_service(api):
    assert (await api.client.get("/research/images", params={"name": "Goa"})).status_code == 401
    h = await api.signed_in()

    class Images:
        async def images(self, names):
            return [{"name": n, "image_url": "https://upload.wikimedia.org/x.jpg",
                     "page_url": "https://en.wikipedia.org/wiki/Goa"} for n in names]

    api.app.state.images = Images()
    res = await api.client.get("/research/images", params=[("name", "Goa"), ("name", "Panaji")], headers=h)
    assert res.status_code == 200 and [i["name"] for i in res.json()] == ["Goa", "Panaji"]
    assert (await api.client.get("/research/images", headers=h)).status_code == 422

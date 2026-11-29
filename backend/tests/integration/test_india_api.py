"""India-only: foreign places are refused with a clear message and Indian suggestions."""

from datetime import date, timedelta


def _trip(**over):
    base = {"title": "T", "destination_name": "Goa", "origin": "Kanpur", "start_date": str(date.today() + timedelta(days=10)),
            "end_date": str(date.today() + timedelta(days=13))}
    return {**base, **over}


async def test_foreign_destination_is_refused_with_suggestions(api):
    h = await api.signed_in("in1@example.com")
    res = await api.client.post("/trips", json=_trip(destination_name="Switzerland"), headers=h)
    assert res.status_code == 422
    body = res.json()
    assert body["error_code"] == "outside_india"
    assert body["message"].startswith("I plan trips in India only.")
    assert {s["name"] for s in body["details"]["suggestions"]} >= {"Kashmir", "Manali"}


async def test_foreign_origin_is_refused(api):
    h = await api.signed_in("in2@example.com")
    res = await api.client.post("/trips", json=_trip(origin="London"), headers=h)
    assert res.status_code == 422 and res.json()["error_code"] == "outside_india"


async def test_indian_trip_is_accepted(api):
    h = await api.signed_in("in3@example.com")
    assert (await api.client.post("/trips", json=_trip(), headers=h)).status_code == 201


async def test_public_check_endpoint(api):
    bad = (await api.client.get("/india/check", params={"destination": "Paris"})).json()
    assert bad["ok"] is False and bad["suggestions"][0]["name"] == "Pondicherry"
    assert (await api.client.get("/india/check", params={"destination": "Goa", "origin": "Etawah"})).json()["ok"]

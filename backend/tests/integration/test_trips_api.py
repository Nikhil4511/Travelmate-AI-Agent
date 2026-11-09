from __future__ import annotations

import asyncio
from datetime import date, timedelta

import pytest

pytestmark = pytest.mark.integration

TODAY = date.today()
VALID = {
    "title": "Lisbon in spring", "destination_name": "Lisbon", "origin": "Delhi",
    "start_date": str(TODAY + timedelta(days=30)), "end_date": str(TODAY + timedelta(days=36)),
    "adults": 2, "children": 1, "budget_total": "2500.50", "currency": "EUR",
    "preferences": {"interests": ["food", "history"], "pace": "relaxed"},
}


async def test_create_get_list_roundtrip(api):
    h = await api.signed_in()
    res = await api.client.post("/trips", json=VALID, headers=h)
    assert res.status_code == 201
    trip = res.json()
    assert trip["status"] == "draft" and trip["budget_total"] == "2500.50" and trip["preferences"]["pace"] == "relaxed"
    assert (await api.client.get(f"/trips/{trip['id']}", headers=h)).json() == trip
    page = (await api.client.get("/trips", headers=h)).json()
    assert page["total"] == 1 and page["items"][0]["id"] == trip["id"]


async def test_optional_fields_can_be_skipped(api):
    h = await api.signed_in()
    minimal = {k: VALID[k] for k in ("title", "destination_name", "start_date", "end_date")}
    res = await api.client.post("/trips", json=minimal, headers=h)
    assert res.status_code == 201
    body = res.json()
    assert body["adults"] == 1 and body["children"] == 0 and body["budget_total"] is None and body["currency"] == "USD"


@pytest.mark.parametrize("override", [
    {"title": ""}, {"title": "   "}, {"destination_name": ""}, {"adults": 0}, {"adults": 21}, {"children": -1},
    {"currency": "usd"}, {"currency": "US"}, {"budget_total": "-5"}, {"budget_total": "NaN"},
    {"budget_total": "Infinity"}, {"budget_total": "abc"}, {"budget_total": "99999999999"},
    {"start_date": "2027-13-45"}, {"end_date": "2000-01-01"},
    {"end_date": str(TODAY + timedelta(days=400))},                      # longer than the 90-day cap
    {"start_date": str(TODAY + timedelta(days=5000)), "end_date": str(TODAY + timedelta(days=5003))},
    {"preferences": {"a": "x" * 9000}}, {"preferences": {"a": {"b": {"c": {"d": {"e": 1}}}}}},
    {"preferences": "not a dict"}, {"title": "x" * 201},
    {"user_id": "00000000-0000-0000-0000-000000000001"}, {"status": "planned"}, {"id": "x"},   # mass assignment
])
async def test_invalid_trips_are_rejected(api, override):
    h = await api.signed_in()
    res = await api.client.post("/trips", json={**VALID, **override}, headers=h)
    assert res.status_code == 422, override
    assert (await api.client.get("/trips", headers=h)).json()["total"] == 0


async def test_patch_changes_only_what_was_sent_and_revalidates_merged_dates(api):
    h = await api.signed_in()
    trip = (await api.client.post("/trips", json=VALID, headers=h)).json()
    ok = await api.client.patch(f"/trips/{trip['id']}", json={"title": "Renamed", "adults": 3}, headers=h)
    assert ok.status_code == 200 and ok.json()["title"] == "Renamed" and ok.json()["destination_name"] == "Lisbon"
    # each field is valid alone, but moving the start past the existing end is invalid once merged
    moved = {"start_date": str(TODAY + timedelta(days=60))}
    bad = await api.client.patch(f"/trips/{trip['id']}", json=moved, headers=h)
    assert bad.status_code == 422
    cleared = await api.client.patch(f"/trips/{trip['id']}", json={"title": None}, headers=h)
    assert cleared.status_code == 422
    assert (await api.client.get(f"/trips/{trip['id']}", headers=h)).json()["title"] == "Renamed"
    for forbidden in ({"user_id": "x"}, {"status": "planned"}, {"id": "x"}, {"preferences": {"a": "x" * 9000}}):
        assert (await api.client.patch(f"/trips/{trip['id']}", json=forbidden, headers=h)).status_code == 422


async def test_patch_can_clear_optional_fields(api):
    h = await api.signed_in()
    trip = (await api.client.post("/trips", json=VALID, headers=h)).json()
    res = await api.client.patch(f"/trips/{trip['id']}", json={"budget_total": None, "origin": None}, headers=h)
    assert res.status_code == 200 and res.json()["budget_total"] is None and res.json()["origin"] is None


async def test_duplicate_and_delete(api):
    h = await api.signed_in()
    trip = (await api.client.post("/trips", json=VALID, headers=h)).json()
    dup = await api.client.post(f"/trips/{trip['id']}/duplicate", headers=h)
    assert dup.status_code == 201 and dup.json()["id"] != trip["id"]
    assert dup.json()["title"] == "Copy of Lisbon in spring" and dup.json()["status"] == "draft"
    assert (await api.client.delete(f"/trips/{trip['id']}", headers=h)).status_code == 204
    assert (await api.client.get(f"/trips/{trip['id']}", headers=h)).status_code == 404
    assert (await api.client.delete(f"/trips/{trip['id']}", headers=h)).status_code == 404
    assert (await api.client.get("/trips", headers=h)).json()["total"] == 1


async def test_pagination_and_bounds(api):
    h = await api.signed_in()
    for i in range(5):
        await api.client.post("/trips", json={**VALID, "title": f"t{i}"}, headers=h)
    p1 = (await api.client.get("/trips?limit=2&offset=0", headers=h)).json()
    p2 = (await api.client.get("/trips?limit=2&offset=2", headers=h)).json()
    p3 = (await api.client.get("/trips?limit=2&offset=4", headers=h)).json()
    ids = [t["id"] for p in (p1, p2, p3) for t in p["items"]]
    assert p1["total"] == 5 and len(ids) == 5 and len(set(ids)) == 5          # stable order, no overlaps
    for bad in ("limit=0", "limit=101", "offset=-1", "limit=abc", "offset=99999999"):
        assert (await api.client.get(f"/trips?{bad}", headers=h)).status_code == 422, bad


async def test_per_user_trip_quota(db_url, redis_url):
    from tests.api_helpers import make_api
    async with make_api(db_url, redis_url, max_trips_per_user=2) as api:
        h = await api.signed_in()
        codes = [(await api.client.post("/trips", json=VALID, headers=h)).status_code for _ in range(3)]
        assert codes == [201, 201, 403]


async def test_malformed_ids_are_validation_errors_not_server_errors(api):
    h = await api.signed_in()
    for bad in ("1", "not-a-uuid", "1;DROP TABLE trips", "%00", "../../etc/passwd"):
        res = await api.client.get(f"/trips/{bad}", headers=h)
        assert res.status_code in (404, 422), bad


async def test_concurrent_creates_all_succeed_and_are_all_owned_by_caller(api):
    h = await api.signed_in()
    results = await asyncio.gather(*[api.client.post("/trips", json=VALID, headers=h) for _ in range(8)])
    assert all(r.status_code == 201 for r in results)
    assert (await api.sql("SELECT count(DISTINCT user_id) FROM trips"))[0][0] == 1

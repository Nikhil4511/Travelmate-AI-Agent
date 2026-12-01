"""Authorization & input-attack tests. Treated as release blockers (see Phase 1 testing strategy)."""

from __future__ import annotations

import re
import uuid
from datetime import date, timedelta

import pytest

from tests.api_helpers import STRONG, make_api

pytestmark = pytest.mark.integration

TRIP = {"title": "Secret plans", "destination_name": "Goa", "start_date": str(date.today() + timedelta(days=20)),
        "end_date": str(date.today() + timedelta(days=24)), "budget_total": "4000.00",
        "preferences": {"note": "private"}}
GHOST = "00000000-0000-4000-8000-000000000000"


def scrub(body: dict) -> dict:
    return {k: v for k, v in body.items() if k != "request_id"}


async def two_users(api):
    alice = await api.signed_in("alice@example.com")
    bob = await api.signed_in("bob@example.com")
    trip = (await api.client.post("/trips", json=TRIP, headers=alice)).json()
    return alice, bob, trip


# ------------------------------------------------------------------ cross-user access (IDOR)
@pytest.mark.parametrize("method,suffix,body", [
    ("GET", "", None), ("PATCH", "", {"title": "pwned"}), ("DELETE", "", None), ("POST", "/duplicate", None),
])
async def test_another_users_trip_looks_exactly_like_a_missing_one(api, method, suffix, body):
    alice, bob, trip = await two_users(api)
    real = await api.client.request(method, f"/trips/{trip['id']}{suffix}", headers=bob, json=body)
    ghost = await api.client.request(method, f"/trips/{GHOST}{suffix}", headers=bob, json=body)
    assert real.status_code == ghost.status_code == 404
    assert scrub(real.json()) == scrub(ghost.json())              # no existence oracle
    # and nothing about Alice's trip changed
    after = (await api.client.get(f"/trips/{trip['id']}", headers=alice)).json()
    assert after == trip
    assert (await api.client.get("/trips", headers=alice)).json()["total"] == 1


async def test_listing_never_includes_other_users_trips(api):
    alice, bob, _ = await two_users(api)
    assert (await api.client.get("/trips", headers=bob)).json() == {"items": [], "total": 0, "limit": 20, "offset": 0}
    await api.client.post("/trips", json={**TRIP, "title": "Bob's"}, headers=bob)
    titles = [t["title"] for t in (await api.client.get("/trips", headers=alice)).json()["items"]]
    assert titles == ["Secret plans"]


async def test_cannot_create_a_trip_for_someone_else(api):
    alice, bob, _ = await two_users(api)
    alice_id = (await api.client.get("/auth/me", headers=alice)).json()["id"]
    res = await api.client.post("/trips", json={**TRIP, "user_id": alice_id}, headers=bob)
    assert res.status_code == 422
    owner = (await api.sql("SELECT u.email FROM trips t JOIN users u ON u.id=t.user_id ORDER BY t.created_at"))
    assert [r[0] for r in owner] == ["alice@example.com"]


async def test_a_deleted_users_trips_are_gone_and_their_ids_stay_dead(api):
    alice, _, trip = await two_users(api)
    await api.sql("DELETE FROM users WHERE email='alice@example.com'")
    assert (await api.client.get(f"/trips/{trip['id']}", headers=alice)).status_code == 401
    assert (await api.sql("SELECT count(*) FROM trips"))[0][0] == 0


# ------------------------------------------------------------------ every route is protected
PUBLIC = {("POST", "/auth/register"), ("POST", "/auth/login"), ("POST", "/auth/password/forgot"),
          ("POST", "/auth/password/reset"), ("GET", "/health"), ("GET", "/health/ready"), ("GET", "/india/check"), ("GET", "/destinations"), ("GET", "/destinations/pictures"),
          ("GET", "/docs"), ("GET", "/openapi.json"), ("GET", "/docs/oauth2-redirect"),
          # The payment provider calls this without a user session; it is protected by an HMAC signature instead
          # (a bad signature is refused: see test_payments_api.py).
          ("POST", "/payments/webhook")}


def openapi_operations(app) -> set[tuple[str, str]]:
    """(METHOD, path template) for every documented operation. Uses the public OpenAPI schema, not router internals."""
    schema = app.openapi()
    return {(m.upper(), path) for path, ops in schema["paths"].items() for m in ops
            if m.upper() in {"GET", "POST", "PUT", "PATCH", "DELETE"}}


async def test_every_documented_route_requires_authentication_unless_explicitly_public(api):
    """A NEW route that forgets authentication fails this test."""
    checked = 0
    for method, template in sorted(openapi_operations(api.app)):
        if (method, template) in PUBLIC:
            continue
        path = re.sub(r"\{[^}]+\}", str(uuid.uuid4()), template)
        res = await api.client.request(method, path, json={} if method in {"POST", "PATCH", "PUT"} else None)
        assert res.status_code == 401, f"{method} {template} is reachable without authentication ({res.status_code})"
        checked += 1
    assert checked >= 10                                         # the walk really covered the routes


async def test_public_allow_list_has_no_stale_entries(api):
    stale = {p for p in PUBLIC if p not in openapi_operations(api.app)} - {("GET", "/docs"), ("GET", "/openapi.json"),
                                                                           ("GET", "/docs/oauth2-redirect")}
    assert stale == set()


# ------------------------------------------------------------------ roles
async def test_admin_endpoints_enforce_role_on_the_backend(api):
    user = await api.signed_in("user@example.com")
    assert (await api.client.get("/admin/stats")).status_code == 401
    assert (await api.client.get("/admin/stats", headers=user)).status_code == 403
    await api.app.state.auth_service.promote_to_admin("User@Example.com")
    assert (await api.client.get("/admin/stats", headers=user)).json() == {"users": 1, "trips": 0}


async def test_role_cannot_be_self_assigned_through_any_endpoint(api):
    h = await api.signed_in()
    attempts = [("/auth/register", {"email": "x@example.com", "password": STRONG, "role": "admin"}),
                ("/auth/password/change", {"current_password": STRONG, "new_password": "n" * 14, "role": "admin"})]
    for path, payload in attempts:
        assert (await api.client.post(path, json=payload, headers=h)).status_code == 422
    assert (await api.client.patch("/auth/me", json={"role": "admin"}, headers=h)).status_code == 405
    assert (await api.sql("SELECT role FROM users"))[0][0] == "user"


# ------------------------------------------------------------------ forged / foreign credentials
async def test_token_from_another_deployment_secret_is_worthless(api, db_url, redis_url):
    headers = await api.signed_in()
    # same database, different SECRET_KEY
    async with make_api(db_url, redis_url, secret_key="z" * 40, flush=False) as other:
        assert (await other.client.get("/auth/me", headers=headers)).status_code == 401


async def test_guessing_and_tampering_with_tokens_fails(api):
    headers = await api.signed_in()
    token = headers["Authorization"].split()[1]
    tampered = [token[:-1] + ("A" if token[-1] != "A" else "B"), token.upper(), token + "x", token[1:]]
    for t in tampered:
        assert (await api.client.get("/auth/me", headers={"Authorization": f"Bearer {t}"})).status_code == 401, t


async def test_each_login_gets_a_fresh_token_no_session_fixation(api):
    await api.register()
    t1 = (await api.login()).json()["session_token"]
    t2 = (await api.login()).json()["session_token"]
    assert t1 != t2
    # a token an attacker pre-supplies cannot be adopted: login ignores any incoming Authorization header
    res = await api.login(headers={"Authorization": f"Bearer {t1}"})
    assert res.json()["session_token"] not in (t1, t2)


# ------------------------------------------------------------------ injection & hostile input
SQLI = ["' OR '1'='1", "'; DROP TABLE users; --", "\" OR 1=1 --", "admin'--", "1; SELECT pg_sleep(5)",
        "%' UNION SELECT NULL--"]


@pytest.mark.parametrize("payload", SQLI)
async def test_sql_injection_attempts_are_inert(api, payload):
    h = await api.signed_in()
    assert (await api.login(payload, payload)).status_code == 401                        # login: generic failure
    assert (await api.register(payload, STRONG)).status_code == 422                       # not an email
    res = await api.client.post("/trips", json={**TRIP, "title": payload, "destination_name": payload}, headers=h)
    assert res.status_code == 201 and res.json()["title"] == payload                      # stored verbatim, as data
    assert (await api.client.get(f"/trips/{payload}", headers=h)).status_code in (404, 422)
    assert (await api.client.get(f"/trips?limit={payload}", headers=h)).status_code == 422
    assert (await api.client.post("/auth/password/forgot", json={"email": payload})).status_code == 202
    # schema is intact and data survived
    assert (await api.sql("SELECT count(*) FROM users"))[0][0] == 1
    assert (await api.sql("SELECT count(*) FROM trips"))[0][0] == 1


XSS = ["<script>alert(1)</script>", "\"><img src=x onerror=alert(1)>", "javascript:alert(1)", "<svg/onload=alert(1)>"]


@pytest.mark.parametrize("payload", XSS)
async def test_xss_payloads_are_data_returned_as_json_never_as_html(api, payload):
    h = await api.signed_in()
    reg = await api.register("x@example.com", display_name=payload)
    assert reg.status_code == 201 and reg.json()["display_name"] == payload
    created = await api.client.post("/trips", json={**TRIP, "title": payload}, headers=h)
    res = await api.client.get(f"/trips/{created.json()['id']}", headers=h)
    assert res.headers["content-type"].startswith("application/json")      # a browser will not render it as HTML
    assert res.headers["x-content-type-options"] == "nosniff"
    assert "default-src 'none'" in res.headers["content-security-policy"]
    assert res.json()["title"] == payload       # the API does not mangle data; the UI must escape (frontend rule)


async def test_oversized_bodies_and_deep_json_are_refused_cleanly(api):
    h = await api.signed_in()
    json_headers = {**h, "content-type": "application/json"}
    big = await api.client.post("/trips", content=b'{"a":"' + b"x" * 2_000_000 + b'"}', headers=json_headers)
    assert big.status_code == 413 and big.json()["error_code"] == "payload_too_large"

    async def chunks():                      # no Content-Length: chunked transfer cannot dodge the limit
        for _ in range(30):
            yield b"x" * 100_000
    streamed = await api.client.post("/trips", content=chunks(), headers=json_headers)
    assert streamed.status_code == 413
    nested = "[" * 5000 + "]" * 5000
    res = await api.client.post("/trips", content=f'{{"title": {nested}}}', headers=json_headers)
    assert res.status_code in (400, 422)
    junk = await api.client.post("/trips", content=b"\xff\xfe\x00not json", headers=json_headers)
    assert junk.status_code in (400, 422)


async def test_wrong_methods_and_content_types_are_rejected(api):
    h = await api.signed_in()
    assert (await api.client.delete("/auth/me", headers=h)).status_code == 405
    assert (await api.client.put("/trips", json=TRIP, headers=h)).status_code == 405
    as_form = await api.client.post("/trips", data={"title": "x"}, headers=h)
    assert as_form.status_code == 422


async def test_no_error_response_ever_contains_a_traceback_or_internal_paths(api):
    h = await api.signed_in()
    responses = [
        await api.client.get("/trips/not-a-uuid", headers=h),
        await api.client.post("/trips", json={"title": 1}, headers=h),
        await api.client.get("/nope"),
        await api.client.post("/auth/login", content=b"{{{", headers={"content-type": "application/json"}),
    ]
    for r in responses:
        assert "Traceback" not in r.text and "/home/" not in r.text and "site-packages" not in r.text


async def test_cors_does_not_allow_foreign_origins_with_credentials(api):
    evil = await api.client.options("/trips", headers={"Origin": "https://evil.example",
                                                       "Access-Control-Request-Method": "GET"})
    assert "access-control-allow-origin" not in evil.headers
    ok = await api.client.options("/trips", headers={"Origin": "http://localhost:8501",
                                                     "Access-Control-Request-Method": "GET"})
    assert ok.headers.get("access-control-allow-origin") == "http://localhost:8501"

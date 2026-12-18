"""Authentication flows against real PostgreSQL + Redis through the real FastAPI app."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from app.core.security import PasswordService
from tests.api_helpers import STRONG, make_api

pytestmark = pytest.mark.integration
GENERIC = "Invalid email or password."


# ------------------------------------------------------------------ registration
async def test_register_creates_user_without_leaking_secrets(api):
    res = await api.register("  Alice@Example.COM ", display_name="Alice")
    assert res.status_code == 201
    body = res.json()
    assert body["email"] == "alice@example.com" and body["role"] == "user" and body["display_name"] == "Alice"
    assert not ({"password", "password_hash", "failed_login_count", "locked_until"} & body.keys())
    row = (await api.sql("SELECT password_hash FROM users"))[0][0]
    assert row.startswith("$argon2id$") and STRONG not in row
    assert (await api.sql("SELECT count(*) FROM user_preferences"))[0][0] == 1


async def test_duplicate_email_is_rejected_case_insensitively(api):
    assert (await api.register("a@example.com")).status_code == 201
    dup = await api.register("A@EXAMPLE.com")
    assert dup.status_code == 409 and dup.json()["error_code"] == "conflict"


async def test_simultaneous_registrations_create_exactly_one_account(api):
    results = await asyncio.gather(*[api.register("race@example.com") for _ in range(6)])
    assert sorted(r.status_code for r in results).count(201) == 1
    assert (await api.sql("SELECT count(*) FROM users"))[0][0] == 1


async def test_weak_password_and_bad_email_are_rejected_without_echoing_input(api):
    weak = await api.register("a@example.com", "short")
    assert weak.status_code == 422 and weak.json()["details"]["problems"]
    assert "short" not in weak.text.replace("at least", "")  # the submitted value is never reflected
    assert (await api.register("not-an-email")).status_code == 422
    assert (await api.sql("SELECT count(*) FROM users"))[0][0] == 0


async def test_mass_assignment_cannot_set_role_or_other_internal_fields(api):
    res = await api.register("a@example.com", role="admin", is_active=False, id="00000000-0000-0000-0000-000000000001")
    assert res.status_code == 422                       # unknown fields are refused, not silently ignored
    ok = await api.register("a@example.com")
    assert ok.json()["role"] == "user"


# ------------------------------------------------------------------ login
async def test_login_returns_session_and_stores_only_a_hash(api):
    await api.register()
    res = await api.login()
    assert res.status_code == 200 and res.headers["cache-control"] == "no-store"
    body = res.json()
    token = body["session_token"]
    assert len(token) >= 43 and body["user"]["email"] == "alice@example.com"
    stored = await api.sql("SELECT token_hash, user_agent_hash FROM auth_sessions")
    assert len(stored) == 1 and token not in stored[0][0] and len(stored[0][0]) == 64
    dump = " ".join(str(c) for row in await api.sql("SELECT * FROM auth_sessions") for c in row)
    assert token not in dump                              # the raw token exists nowhere in the database


async def test_every_login_failure_is_indistinguishable(api):
    await api.register()
    await api.register("disabled@example.com")
    await api.sql("UPDATE users SET is_active=false WHERE email='disabled@example.com'")
    attempts = [
        await api.login("nobody@example.com", STRONG),            # unknown account
        await api.login("alice@example.com", "wrong password!!"),  # wrong password
        await api.login("disabled@example.com", STRONG),          # correct password, disabled account
        await api.login("not an email", STRONG),                  # malformed identifier
    ]
    shapes = {(r.status_code, r.json()["error_code"], r.json()["message"]) for r in attempts}
    assert shapes == {(401, "authentication_failed", GENERIC)}


async def test_unknown_and_locked_accounts_still_burn_argon2_time(api, monkeypatch):
    calls = 0
    original = PasswordService.burn_time

    async def spy(self, password):
        nonlocal calls
        calls += 1
        await original(self, password)

    monkeypatch.setattr(PasswordService, "burn_time", spy)
    await api.register()
    await api.login("nobody@example.com", "whatever password")
    assert calls == 1
    await api.sql("UPDATE users SET locked_until = now() + interval '1 hour'")
    await api.login("alice@example.com", STRONG)
    assert calls == 2


async def test_account_locks_after_repeated_failures_even_for_the_right_password(api):
    await api.register()
    for _ in range(5):
        assert (await api.login(password="wrong password!!")).status_code == 401
    locked = await api.login()                                  # correct password, but locked
    assert locked.status_code == 401 and locked.json()["message"] == GENERIC
    await api.sql("UPDATE users SET locked_until = now() - interval '1 second'")   # lock expires
    assert (await api.login()).status_code == 200
    assert (await api.sql("SELECT failed_login_count, locked_until FROM users"))[0] == (0, None)


async def _minutes_locked(api) -> float:
    rows = await api.sql("SELECT EXTRACT(EPOCH FROM (locked_until - now())) / 60 FROM users")
    return float(rows[0][0])


async def _clear_throttle(api) -> None:
    """Forget the separate per-account request throttle so a long test is not stopped by it."""
    for key in await api.app.state.redis.keys("rl:login:acct:*"):
        await api.app.state.redis.delete(key)


async def test_each_new_lockout_lasts_longer_and_a_good_login_starts_over(api):
    await api.register()
    for _ in range(5):
        await api.login(password="wrong password!!")
    assert 14 < await _minutes_locked(api) <= 15                    # 1st lock: 15 minutes
    await api.sql("UPDATE users SET locked_until = now() - interval '1 second'")
    for _ in range(5):                                              # 5 fresh tries after the lock ended
        assert (await api.login(password="wrong password!!")).status_code == 401
    assert 59 < await _minutes_locked(api) <= 60                    # 2nd lock: 1 hour
    await api.sql("UPDATE users SET locked_until = now() - interval '1 second'")
    for _ in range(5):
        await api.login(password="wrong password!!")
    assert 239 < await _minutes_locked(api) <= 240                  # 3rd lock: 4 hours
    await api.sql("UPDATE users SET locked_until = now() - interval '1 second'")
    assert (await api.login()).status_code == 200                   # right password after the lock ends
    await _clear_throttle(api)
    for _ in range(5):
        await api.login(password="wrong password!!")
    assert 14 < await _minutes_locked(api) <= 15                    # forgiven: back to 15 minutes


async def test_one_typo_after_a_lock_ends_does_not_lock_again(api):
    await api.register()
    for _ in range(5):
        await api.login(password="wrong password!!")
    await api.sql("UPDATE users SET locked_until = now() - interval '1 second'")
    assert (await api.login(password="one more typo!!")).status_code == 401
    assert (await api.sql("SELECT locked_until < now() FROM users"))[0][0] is True   # old lock stays expired
    assert (await api.login()).status_code == 200


async def test_lock_time_is_capped_at_24_hours(api, monkeypatch):
    from app.services.auth import MAX_LOCK_MINUTES, AuthService
    assert MAX_LOCK_MINUTES == 24 * 60
    svc = AuthService.__new__(AuthService)
    svc._s = type("S", (), {"login_lockout_minutes": 15})()
    assert [svc._lock_minutes(n) for n in (1, 2, 3, 4, 5, 6, 9)] == [15, 60, 240, 960, 1440, 1440, 1440]


async def test_parallel_guessing_cannot_slip_past_the_counter(api):
    await api.register()
    await asyncio.gather(*[api.login(password=f"guess number {i}!!") for i in range(12)])
    count, locked = (await api.sql("SELECT failed_login_count, locked_until FROM users"))[0]
    assert count >= 5 and locked is not None                  # atomic increments: none were lost


# ------------------------------------------------------------------ session validation
async def test_me_requires_a_valid_bearer_token(api):
    headers = await api.signed_in()
    ok = await api.client.get("/auth/me", headers=headers)
    assert ok.status_code == 200 and ok.json()["email"] == "alice@example.com"
    token = headers["Authorization"].split()[1]
    for bad in [{}, {"Authorization": "Bearer"}, {"Authorization": "Bearer nope"}, {"Authorization": f"Basic {token}"},
                {"Authorization": f"bearer{token}"}, {"Authorization": "Bearer " + "A" * 5000}]:
        res = await api.client.get("/auth/me", headers=bad)
        assert res.status_code == 401, bad
    # Ambient credentials are ignored: a cookie carrying a valid token does not authenticate.
    api.client.cookies.set("session", token)
    api.client.cookies.set("session_token", token)
    assert (await api.client.get("/auth/me")).status_code == 401
    api.client.cookies.clear()


async def test_logout_revokes_server_side(api):
    headers = await api.signed_in()
    assert (await api.client.post("/auth/logout", headers=headers)).status_code == 204
    assert (await api.client.get("/auth/me", headers=headers)).status_code == 401
    assert (await api.sql("SELECT count(*) FROM auth_sessions WHERE revoked_at IS NOT NULL"))[0][0] == 1


async def test_logout_all_signs_out_every_device(api):
    await api.register()
    tokens = [(await api.login()).json()["session_token"] for _ in range(3)]
    hdr = lambda t: {"Authorization": f"Bearer {t}"}  # noqa: E731
    assert (await api.client.post("/auth/logout-all", headers=hdr(tokens[0]))).status_code == 204
    for t in tokens:
        assert (await api.client.get("/auth/me", headers=hdr(t))).status_code == 401


async def test_idle_and_absolute_expiry_are_enforced(api):
    headers = await api.signed_in()
    await api.sql("UPDATE auth_sessions SET idle_expires_at = now() - interval '1 second'")
    assert (await api.client.get("/auth/me", headers=headers)).status_code == 401
    headers = (await api.signed_in("b@example.com"))
    await api.sql("UPDATE auth_sessions SET absolute_expires_at = now() - interval '1 second' "
                  "WHERE user_id = (SELECT id FROM users WHERE email='b@example.com')")
    assert (await api.client.get("/auth/me", headers=headers)).status_code == 401


async def test_activity_extends_the_idle_window_but_never_past_the_absolute_limit(api):
    headers = await api.signed_in()
    await api.sql("UPDATE auth_sessions SET last_seen_at = now() - interval '5 minutes', "
                  "idle_expires_at = now() + interval '1 minute'")
    assert (await api.client.get("/auth/me", headers=headers)).status_code == 200
    idle, absolute = (await api.sql("SELECT idle_expires_at, absolute_expires_at FROM auth_sessions"))[0]
    assert idle > datetime.now(UTC) + timedelta(minutes=20) and idle <= absolute


async def test_disabling_a_user_kills_their_existing_sessions(api):
    headers = await api.signed_in()
    await api.sql("UPDATE users SET is_active=false")
    assert (await api.client.get("/auth/me", headers=headers)).status_code == 401


# ------------------------------------------------------------------ change password
async def test_change_password_signs_out_other_devices_but_not_this_one(api):
    await api.register()
    here = {"Authorization": f"Bearer {(await api.login()).json()['session_token']}"}
    there = {"Authorization": f"Bearer {(await api.login()).json()['session_token']}"}
    new = "a brand new passphrase 99"
    def change(current: str, new_pw: str):
        return api.client.post("/auth/password/change", headers=here,
                               json={"current_password": current, "new_password": new_pw})

    assert (await change("nope nope nope", new)).status_code == 422
    assert (await change(STRONG, STRONG)).status_code == 422
    assert (await change(STRONG, new)).status_code == 200
    assert (await api.client.get("/auth/me", headers=here)).status_code == 200
    assert (await api.client.get("/auth/me", headers=there)).status_code == 401
    assert (await api.login(password=STRONG)).status_code == 401
    assert (await api.login(password=new)).status_code == 200


# ------------------------------------------------------------------ forgot / reset
async def test_forgot_password_gives_identical_answers_and_only_mails_real_accounts(api):
    await api.register()
    known = await api.client.post("/auth/password/forgot", json={"email": "alice@example.com"})
    unknown = await api.client.post("/auth/password/forgot", json={"email": "ghost@example.com"})
    garbage = await api.client.post("/auth/password/forgot", json={"email": "<<not an email>>"})
    assert {known.status_code, unknown.status_code, garbage.status_code} == {202}
    assert known.json() == unknown.json() == garbage.json()
    assert [e for e, _ in api.outbox] == ["alice@example.com"]


async def test_reset_flow_is_single_use_hashed_and_signs_everyone_out(api):
    headers = await api.signed_in()
    await api.client.post("/auth/password/forgot", json={"email": "alice@example.com"})
    token = api.outbox[0][1]
    stored = await api.sql("SELECT token_hash FROM password_reset_tokens")
    assert token not in stored[0][0] and len(stored[0][0]) == 64

    weak = await api.client.post("/auth/password/reset", json={"token": token, "new_password": "short"})
    assert weak.status_code == 422                                   # a weak password must not burn the link
    new = "after the reset we sail 77"
    ok = await api.client.post("/auth/password/reset", json={"token": token, "new_password": new})
    assert ok.status_code == 200
    again = await api.client.post("/auth/password/reset", json={"token": token, "new_password": new + "x"})
    assert again.status_code == 422                                  # single use
    assert (await api.client.get("/auth/me", headers=headers)).status_code == 401   # old sessions revoked
    assert (await api.login(password=new)).status_code == 200


async def test_reset_resets_a_lockout(api):
    await api.register()
    for _ in range(5):
        await api.login(password="wrong password!!")
    await api.client.post("/auth/password/forgot", json={"email": "alice@example.com"})
    await api.client.post("/auth/password/reset",
                          json={"token": api.outbox[0][1], "new_password": "fresh start phrase 12"})
    assert (await api.login(password="fresh start phrase 12")).status_code == 200


async def test_expired_unknown_and_superseded_reset_tokens_fail(api):
    await api.register()
    await api.client.post("/auth/password/forgot", json={"email": "alice@example.com"})
    await api.client.post("/auth/password/forgot", json={"email": "alice@example.com"})
    old, newest = api.outbox[0][1], api.outbox[1][1]
    body = lambda t: {"token": t, "new_password": "whatever passphrase 55"}  # noqa: E731
    assert (await api.client.post("/auth/password/reset", json=body(old))).status_code == 422       # superseded
    assert (await api.client.post("/auth/password/reset", json=body("x" * 43))).status_code == 422  # unknown
    await api.sql("UPDATE password_reset_tokens SET expires_at = now() - interval '1 second'")
    assert (await api.client.post("/auth/password/reset", json=body(newest))).status_code == 422    # expired


async def test_two_simultaneous_uses_of_one_reset_token_only_one_wins(api):
    await api.register()
    await api.client.post("/auth/password/forgot", json={"email": "alice@example.com"})
    token = api.outbox[0][1]
    results = await asyncio.gather(*[
        api.client.post("/auth/password/reset", json={"token": token, "new_password": f"racing passphrase {i}0"})
        for i in range(5)])
    assert sorted(r.status_code for r in results).count(200) == 1


async def test_reset_requests_are_rate_limited_per_account(api):
    await api.register()
    codes = [(await api.client.post("/auth/password/forgot", json={"email": "alice@example.com"})).status_code
             for _ in range(5)]
    assert codes[:3] == [202, 202, 202] and codes[3:] == [429, 429]
    assert len(api.outbox) == 3


# ------------------------------------------------------------------ rate limiting / fail closed
async def test_per_ip_rate_limit_applies_to_auth_endpoints(db_url, redis_url):
    async with make_api(db_url, redis_url, auth_rate_limit_per_minute=5) as api:
        codes = [(await api.login("nobody@example.com", "whatever password")).status_code for _ in range(7)]
        assert codes[:5] == [401] * 5 and codes[5:] == [429, 429]
        limited = await api.login("nobody@example.com", "whatever password")
        assert limited.json()["details"]["retry_after_seconds"] >= 1


async def test_forwarded_for_is_ignored_unless_explicitly_trusted(db_url, redis_url):
    async with make_api(db_url, redis_url, auth_rate_limit_per_minute=2) as api:           # NOT trusted
        for spoof in ("1.1.1.1", "2.2.2.2", "3.3.3.3"):
            res = await api.login("n@example.com", "whatever password", headers={"X-Forwarded-For": spoof})
        assert res.status_code == 429                                         # spoofing did not buy a fresh bucket
    async with make_api(db_url, redis_url, auth_rate_limit_per_minute=2, trust_forwarded_for=True) as api:
        for spoof in ("1.1.1.1", "2.2.2.2", "3.3.3.3"):
            res = await api.login("n@example.com", "whatever password", headers={"X-Forwarded-For": spoof})
        assert res.status_code == 401                                         # distinct real users, distinct buckets
        garbage = await api.login("n@example.com", "whatever password", headers={"X-Forwarded-For": "not-an-ip"})
        assert garbage.status_code in (401, 429)                              # bad header falls back, never crashes


async def test_login_fails_closed_when_redis_is_down(db_url):
    async with make_api(db_url, "redis://127.0.0.1:1/0", flush=False) as api:
        res = await api.client.post("/auth/login", json={"email": "a@example.com", "password": "x" * 12})
        assert res.status_code == 503 and res.json()["error_code"] == "service_unavailable"


# ------------------------------------------------------------------ misc
async def test_auth_responses_carry_security_headers_and_request_id(api):
    res = await api.login("nobody@example.com", "whatever password")
    assert res.headers["x-content-type-options"] == "nosniff" and res.headers["x-request-id"]
    assert res.json()["request_id"] == res.headers["x-request-id"]


async def test_password_hash_upgrades_transparently_when_cost_increases(db_url, redis_url):
    async with make_api(db_url, redis_url, argon2_time_cost=1) as api:
        await api.register()
        before = (await api.sql("SELECT password_hash FROM users"))[0][0]
    async with make_api(db_url, redis_url, argon2_time_cost=2) as api:     # operator strengthened the cost
        assert (await api.login()).status_code == 200
        after = (await api.sql("SELECT password_hash FROM users"))[0][0]
    assert after != before and "t=2" in after

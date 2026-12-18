import asyncio

import pytest

from app.core.config import validate_settings
from app.core.exceptions import AppValidationError, ConfigError
from app.core.security import (
    PasswordService,
    hash_token,
    hash_user_agent,
    new_token,
    normalize_email,
    validate_password_policy,
)
from tests.conftest import make_settings

GOOD_PASSWORD = "correct horse battery staple"


@pytest.fixture
def passwords() -> PasswordService:
    return PasswordService(make_settings())


async def test_hash_is_argon2id_salted_and_verifies(passwords):
    h1, h2 = await passwords.hash(GOOD_PASSWORD), await passwords.hash(GOOD_PASSWORD)
    assert h1.startswith("$argon2id$") and h1 != h2          # algorithm + per-hash random salt
    assert GOOD_PASSWORD not in h1
    assert await passwords.verify(h1, GOOD_PASSWORD) is True


async def test_wrong_password_and_garbage_hash_are_just_false(passwords):
    h = await passwords.hash(GOOD_PASSWORD)
    assert await passwords.verify(h, "wrong password entirely") is False
    assert await passwords.verify("not-a-hash", GOOD_PASSWORD) is False
    assert await passwords.verify("", GOOD_PASSWORD) is False


async def test_needs_rehash_when_parameters_are_strengthened():
    weak = PasswordService(make_settings(argon2_time_cost=1))
    strong = PasswordService(make_settings(argon2_time_cost=2))
    h = await weak.hash(GOOD_PASSWORD)
    assert weak.needs_rehash(h) is False and strong.needs_rehash(h) is True


async def test_hashing_does_not_block_the_event_loop():
    svc = PasswordService(make_settings(argon2_memory_cost_kib=65_536, argon2_time_cost=2, argon2_parallelism=1))
    ticks = 0

    async def ticker():
        nonlocal ticks
        while True:
            await asyncio.sleep(0.005)
            ticks += 1

    task = asyncio.create_task(ticker())
    await svc.hash(GOOD_PASSWORD)
    task.cancel()
    assert ticks >= 3  # loop kept running while Argon2 worked


async def test_burn_time_runs_without_error(passwords):
    await passwords.burn_time("anything")


def test_tokens_are_long_unique_and_hash_is_keyed():
    tokens = {new_token() for _ in range(500)}
    assert len(tokens) == 500 and all(len(t) >= 43 for t in tokens)        # >= 256 bits as urlsafe base64
    t = new_token()
    assert hash_token(t, "k" * 40) == hash_token(t, "k" * 40)              # stable for lookup
    assert hash_token(t, "k" * 40) != hash_token(t, "j" * 40)              # key-dependent
    assert t not in hash_token(t, "k" * 40) and len(hash_token(t, "k" * 40)) == 64


def test_user_agent_hash_never_stores_raw_value():
    assert hash_user_agent(None) is None
    assert "Mozilla" not in (hash_user_agent("Mozilla/5.0") or "")


@pytest.mark.parametrize("raw,expected", [
    ("  Person@Example.COM ", "person@example.com"),
    ("a.b+tag@sub.example.org", "a.b+tag@sub.example.org"),
    ("o'brien@example.ie", "o'brien@example.ie"),
])
def test_email_normalisation(raw, expected):
    assert normalize_email(raw) == expected


@pytest.mark.parametrize("bad", [
    "", "plain", "a@b", "a@@b.com", "a b@c.com", "a@b..com", "x@y.c", "a@b.com\nBcc: evil@x.com",
    "a" * 65 + "@example.com", "a@" + "b" * 250 + ".com", "<script>@x.com", '"quoted"@x.com', "a(b)@x.com",
    ".a@x.com", "a.@x.com", "a@-x.com", "a'b\"c@x.com\x00",
])
def test_bad_emails_rejected(bad):
    with pytest.raises(AppValidationError):
        normalize_email(bad)


def test_password_policy_accepts_a_good_passphrase():
    validate_password_policy(GOOD_PASSWORD, email="person@example.com")


@pytest.mark.parametrize("pw,fragment", [
    ("short1!", "at least 12"),
    ("x" * 129, "at most 128"),
    ("            ", "whitespace"),
    ("aaaaaaaaaaaaaa", "repetitive"),
    ("Password12345", "common"),
    ("my-person-secret-ok", "email name"),
])
def test_password_policy_rejections(pw, fragment):
    with pytest.raises(AppValidationError) as exc:
        validate_password_policy(pw, email="person@example.com")
    assert any(fragment in p for p in exc.value.details["problems"])


def test_production_refuses_weak_argon2():
    prod = dict(environment="production", database_url="postgresql+asyncpg://u:p@d/x", redis_url="redis://:p@r/0",
                cors_allowed_origins=["https://a.example"], app_base_url="https://a.example")
    with pytest.raises(ConfigError, match="ARGON2"):
        validate_settings(make_settings(**prod))
    validate_settings(make_settings(argon2_time_cost=3, argon2_memory_cost_kib=65_536, argon2_parallelism=4,
                                    nominatim_user_agent="TravelMateAI/1.0 (ops@example.com)", **prod))


def test_trailing_newline_cannot_sneak_through_after_normalisation():
    from app.core.security import _EMAIL_RE
    assert _EMAIL_RE.fullmatch("a@b.com\n") is None

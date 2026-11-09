"""Security primitives: Argon2id password hashing, opaque session tokens, input policy.

Design notes
- Passwords: Argon2id via argon2-cffi. Hashing is CPU/memory heavy, so it runs in a worker thread
  and never blocks the event loop. Unknown users are verified against a dummy hash so response time
  does not reveal whether an account exists.
- Session/reset tokens: 256-bit random, shown to the client once, stored only as HMAC-SHA256 keyed
  with SECRET_KEY. A database leak alone therefore cannot be replayed as valid tokens.
  (Rotating SECRET_KEY invalidates all sessions and reset tokens, which is the intended behaviour.)
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import re
import secrets
import unicodedata

from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from app.core.config import Settings
from app.core.exceptions import AppValidationError

PASSWORD_MIN_LENGTH = 12
PASSWORD_MAX_LENGTH = 128  # bounds Argon2 work an attacker can force per request
EMAIL_MAX_LENGTH = 254

# Small built-in deny-list of the most reused passwords. A larger breached-password check can be added later.
_COMMON_PASSWORDS = frozenset(
    p.lower()
    for p in (
        "password1234", "password12345", "123456789012", "1234567890123", "qwertyuiop12", "qwerty123456",
        "letmein12345", "welcome12345", "administrator", "iloveyou1234", "passw0rd1234", "changeme1234",
        "travelmate123", "travelmateai1", "abcdefghijkl", "111111111111", "000000000000", "password!234",
    )
)
# Local part: RFC 5322 unquoted "atext" only (no <, >, quotes, parentheses, spaces); quoted forms are not accepted.
_ATEXT = r"[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+"
_DOMAIN = r"[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?\.[A-Za-z]{2,63}"
_EMAIL_RE = re.compile(rf"{_ATEXT}(?:\.{_ATEXT})*@{_DOMAIN}")  # used with fullmatch ($ would allow a trailing newline)


def normalize_email(raw: str) -> str:
    """Trim, NFKC-normalise and lowercase; raise if it is not a plausible address."""
    email = unicodedata.normalize("NFKC", raw).strip().lower()
    local = email.split("@", 1)[0]
    if len(email) > EMAIL_MAX_LENGTH or len(local) > 64 or not _EMAIL_RE.fullmatch(email) or ".." in email:
        raise AppValidationError("Enter a valid email address.")
    return email


def validate_password_policy(password: str, *, email: str | None = None) -> None:
    """Length-first policy (NIST 800-63B style). Raises AppValidationError listing every problem."""
    problems: list[str] = []
    if len(password) < PASSWORD_MIN_LENGTH:
        problems.append(f"Use at least {PASSWORD_MIN_LENGTH} characters.")
    if len(password) > PASSWORD_MAX_LENGTH:
        problems.append(f"Use at most {PASSWORD_MAX_LENGTH} characters.")
    if password and not password.strip():
        problems.append("Password cannot be only whitespace.")
    if len(set(password)) < 4 and password:
        problems.append("Password is too repetitive.")
    if password.lower() in _COMMON_PASSWORDS:
        problems.append("That password is too common.")
    if email:
        local = email.split("@", 1)[0]
        if len(local) >= 4 and local in password.lower():
            problems.append("Password must not contain your email name.")
    if problems:
        raise AppValidationError("Password does not meet requirements.", details={"problems": problems})


class PasswordService:
    def __init__(self, settings: Settings) -> None:
        self._hasher = PasswordHasher(
            time_cost=settings.argon2_time_cost,
            memory_cost=settings.argon2_memory_cost_kib,
            parallelism=settings.argon2_parallelism,
            type=Type.ID,
        )
        # Hash of a random value nobody knows: used to burn equal time for unknown accounts.
        self._dummy_hash = self._hasher.hash(secrets.token_urlsafe(24))

    async def hash(self, password: str) -> str:
        return await asyncio.to_thread(self._hasher.hash, password)

    async def verify(self, stored_hash: str, password: str) -> bool:
        try:
            return bool(await asyncio.to_thread(self._hasher.verify, stored_hash, password))
        except (VerifyMismatchError, VerificationError, InvalidHashError):
            return False

    async def burn_time(self, password: str) -> None:
        """Equalise timing when the account does not exist. Result is intentionally ignored."""
        await self.verify(self._dummy_hash, password)

    def needs_rehash(self, stored_hash: str) -> bool:
        return self._hasher.check_needs_rehash(stored_hash)


def new_token() -> str:
    """256 bits of CSPRNG output, URL-safe. Returned to the client once; never stored."""
    return secrets.token_urlsafe(32)


def hash_token(token: str, secret_key: str) -> str:
    """Keyed hash for storage and lookup (64 hex chars)."""
    return hmac.new(secret_key.encode(), token.encode(), hashlib.sha256).hexdigest()


def hash_user_agent(user_agent: str | None) -> str | None:
    return hashlib.sha256(user_agent.encode()).hexdigest() if user_agent else None

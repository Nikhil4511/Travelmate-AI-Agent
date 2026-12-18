"""Authentication service: registration, login, server-managed sessions, password change/reset.

Security properties (each covered by tests):
- Every login failure (unknown email, wrong password, locked, disabled) returns the SAME error, and unknown or locked
  accounts still burn equal Argon2 time, so neither message nor timing reveals which accounts exist.
- Failed attempts are counted with one atomic UPDATE, so parallel guesses cannot undercount.
- Sessions are opaque; only an HMAC of the token is stored. Idle and absolute expiry are enforced on every request.
- Password change/reset revokes sessions server-side; reset tokens are single-use, short-lived and stored hashed.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.exceptions import AppValidationError, AuthError, ConflictError, NotFound
from app.core.logging import get_logger
from app.core.security import (
    PasswordService,
    hash_token,
    hash_user_agent,
    new_token,
    normalize_email,
    validate_password_policy,
)
from app.models import AuthSession, PasswordResetToken, User, UserPreference
from app.services.email import EmailSender
from app.services.rate_limit import RateLimiter

logger = get_logger(__name__)

LOGIN_FAILED = "Invalid email or password."
LAST_SEEN_RESOLUTION = timedelta(seconds=60)  # avoid a database write on every single request
MAX_LOCK_MINUTES = 24 * 60            # no lock ever lasts longer than a day
LOCK_MEMORY_SECONDS = 2 * 24 * 3600   # how long the "this account was locked before" memory is kept


@dataclass(frozen=True)
class AuthContext:
    user: User
    session_id: uuid.UUID


@dataclass(frozen=True)
class NewSession:
    token: str
    idle_expires_at: datetime
    absolute_expires_at: datetime
    user: User


def _now() -> datetime:
    return datetime.now(UTC)


class AuthService:
    def __init__(
        self,
        settings: Settings,
        session_factory: async_sessionmaker[AsyncSession],
        passwords: PasswordService,
        limiter: RateLimiter,
        email: EmailSender,
    ) -> None:
        self._s = settings
        self._sessions = session_factory
        self._passwords = passwords
        self._limiter = limiter
        self._email = email
        self._key = settings.secret_key.get_secret_value()

    # ------------------------------------------------------------------ registration
    async def register(self, raw_email: str, password: str, display_name: str | None) -> User:
        email = normalize_email(raw_email)
        validate_password_policy(password, email=email)
        password_hash = await self._passwords.hash(password)
        user = User(email=email, password_hash=password_hash, display_name=(display_name or "").strip() or None,
                    password_changed_at=_now())
        async with self._sessions() as db:
            db.add(user)
            try:
                await db.flush()
                db.add(UserPreference(user_id=user.id))
                await db.commit()
            except IntegrityError as exc:  # unique(lower(email)); also covers two simultaneous registrations
                await db.rollback()
                raise ConflictError("An account with this email already exists.") from exc
        logger.info("user_registered", user_id=str(user.id))
        return user

    # ------------------------------------------------------------------ login / sessions
    async def login(self, raw_email: str, password: str, *, user_agent: str | None) -> NewSession:
        try:
            email = normalize_email(raw_email)
        except AppValidationError:
            await self._passwords.burn_time(password)
            raise AuthError(LOGIN_FAILED) from None

        # Per-account throttle (cannot be spoofed, unlike client IP): bounds Argon2 CPU spent on one target.
        await self._limiter.check(
            f"login:acct:{hash_token(email, self._key)[:24]}",
            limit=self._s.login_max_failures * 4,
            window_seconds=self._s.login_lockout_minutes * 60,
        )

        now = _now()
        async with self._sessions() as db:
            user = (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()
            if user is None:
                await self._passwords.burn_time(password)
                raise AuthError(LOGIN_FAILED)
            if user.locked_until is not None and user.locked_until > now:
                await self._passwords.burn_time(password)
                logger.info("login_rejected_locked", user_id=str(user.id))
                raise AuthError(LOGIN_FAILED)

            if not await self._passwords.verify(user.password_hash, password) or not user.is_active:
                await self._record_failure(db, user.id)
                raise AuthError(LOGIN_FAILED)

            if self._passwords.needs_rehash(user.password_hash):
                user.password_hash = await self._passwords.hash(password)
            user.failed_login_count = 0
            user.locked_until = None
            session = await self._create_session(db, user.id, user_agent)
            await db.commit()
            await self._limiter.reset(f"lockstage:{user.id}")   # a good login forgives earlier lockouts
            logger.info("login_succeeded", user_id=str(user.id))
            return NewSession(session[0], session[1].idle_expires_at, session[1].absolute_expires_at, user)

    def _lock_minutes(self, stage: int) -> int:
        """1st lock = LOGIN_LOCKOUT_MINUTES (15), then x4 each time: 15, 60, 240, 960, then capped at 24 hours."""
        return min(self._s.login_lockout_minutes * 4 ** max(stage - 1, 0), MAX_LOCK_MINUTES)

    async def _record_failure(self, db: AsyncSession, user_id: uuid.UUID) -> None:
        count = (await db.execute(
            update(User).where(User.id == user_id)
            .values(failed_login_count=User.failed_login_count + 1).returning(User.failed_login_count)
        )).scalar_one()
        # Every `login_max_failures` wrong guesses in a row lock the account; each new lock lasts longer.
        if count % self._s.login_max_failures == 0:
            stage = await self._limiter.bump(f"lockstage:{user_id}", ttl_seconds=LOCK_MEMORY_SECONDS)
            minutes = self._lock_minutes(stage)
            await db.execute(update(User).where(User.id == user_id).values(
                locked_until=_now() + timedelta(minutes=minutes)))
            logger.warning("account_locked", user_id=str(user_id), failures=count, stage=stage, minutes=minutes)
        await db.commit()

    async def _create_session(
        self, db: AsyncSession, user_id: uuid.UUID, user_agent: str | None
    ) -> tuple[str, AuthSession]:
        now = _now()
        token = new_token()
        absolute = now + timedelta(hours=self._s.session_absolute_lifetime_hours)
        row = AuthSession(
            user_id=user_id,
            token_hash=hash_token(token, self._key),
            last_seen_at=now,
            idle_expires_at=min(now + timedelta(minutes=self._s.session_idle_timeout_minutes), absolute),
            absolute_expires_at=absolute,
            user_agent_hash=hash_user_agent(user_agent),
        )
        db.add(row)
        await db.flush()
        return token, row

    async def authenticate(self, token: str) -> AuthContext:
        """Resolve a bearer token to its user, enforcing revocation, idle/absolute expiry and active status."""
        if not token or len(token) > 200:
            raise AuthError()
        now = _now()
        async with self._sessions() as db:
            found = (await db.execute(
                select(AuthSession, User).join(User, User.id == AuthSession.user_id)
                .where(AuthSession.token_hash == hash_token(token, self._key))
            )).first()
            if found is None:
                raise AuthError()
            session, user = found
            if (session.revoked_at is not None or session.idle_expires_at <= now
                    or session.absolute_expires_at <= now or not user.is_active):
                raise AuthError()
            if now - session.last_seen_at > LAST_SEEN_RESOLUTION:  # sliding idle window
                session.last_seen_at = now
                session.idle_expires_at = min(
                    now + timedelta(minutes=self._s.session_idle_timeout_minutes), session.absolute_expires_at)
                await db.commit()
            db.expunge(user)
            return AuthContext(user=user, session_id=session.id)

    async def logout(self, session_id: uuid.UUID) -> None:
        async with self._sessions() as db:
            await db.execute(update(AuthSession).where(AuthSession.id == session_id, AuthSession.revoked_at.is_(None))
                             .values(revoked_at=_now()))
            await db.commit()

    async def revoke_all_sessions(self, user_id: uuid.UUID, *, except_session: uuid.UUID | None = None) -> None:
        async with self._sessions() as db:
            await self._revoke_all(db, user_id, except_session)
            await db.commit()

    @staticmethod
    async def _revoke_all(db: AsyncSession, user_id: uuid.UUID, except_session: uuid.UUID | None = None) -> None:
        stmt = update(AuthSession).where(AuthSession.user_id == user_id, AuthSession.revoked_at.is_(None))
        if except_session is not None:
            stmt = stmt.where(AuthSession.id != except_session)
        await db.execute(stmt.values(revoked_at=_now()))

    # ------------------------------------------------------------------ password change / reset
    async def change_password(self, ctx: AuthContext, current_password: str, new_password: str) -> None:
        async with self._sessions() as db:
            user = (await db.execute(select(User).where(User.id == ctx.user.id))).scalar_one()
            if not await self._passwords.verify(user.password_hash, current_password):
                raise AppValidationError("Current password is incorrect.")
            validate_password_policy(new_password, email=user.email)
            if await self._passwords.verify(user.password_hash, new_password):
                raise AppValidationError("Choose a password different from the current one.")
            user.password_hash = await self._passwords.hash(new_password)
            user.password_changed_at = _now()
            await self._revoke_all(db, user.id, except_session=ctx.session_id)  # other devices are signed out
            await db.commit()
        logger.info("password_changed", user_id=str(ctx.user.id))

    async def request_password_reset(self, raw_email: str) -> None:
        """Always returns normally, whether or not the account exists (no enumeration)."""
        try:
            email = normalize_email(raw_email)
        except AppValidationError:
            return
        await self._limiter.check(
            f"reset:acct:{hash_token(email, self._key)[:24]}", limit=3, window_seconds=3600)
        async with self._sessions() as db:
            user = (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()
            if user is None or not user.is_active:
                return
            token = new_token()
            await db.execute(update(PasswordResetToken)
                             .where(PasswordResetToken.user_id == user.id, PasswordResetToken.used_at.is_(None))
                             .values(used_at=_now()))  # older outstanding links stop working
            db.add(PasswordResetToken(
                user_id=user.id, token_hash=hash_token(token, self._key),
                expires_at=_now() + timedelta(minutes=self._s.password_reset_ttl_minutes)))
            await db.commit()
        await self._email.send_password_reset(email, token)

    async def reset_password(self, token: str, new_password: str) -> None:
        invalid = AppValidationError("This reset link is invalid or has expired.")
        async with self._sessions() as db:
            # Claim the token atomically so two simultaneous uses cannot both succeed.
            claimed = (await db.execute(
                update(PasswordResetToken)
                .where(PasswordResetToken.token_hash == hash_token(token, self._key),
                       PasswordResetToken.used_at.is_(None), PasswordResetToken.expires_at > _now())
                .values(used_at=_now()).returning(PasswordResetToken.user_id)
            )).scalar_one_or_none()
            if claimed is None:
                raise invalid
            user = (await db.execute(select(User).where(User.id == claimed))).scalar_one()
            try:
                validate_password_policy(new_password, email=user.email)
            except AppValidationError:
                await db.rollback()  # weak password must not burn the user's single-use link
                raise
            user.password_hash = await self._passwords.hash(new_password)
            user.password_changed_at = _now()
            user.failed_login_count = 0
            user.locked_until = None
            await self._revoke_all(db, user.id)  # every device must sign in again
            await db.commit()
        await self._limiter.reset(f"lockstage:{user.id}")
        logger.info("password_reset_completed", user_id=str(user.id))

    # ------------------------------------------------------------------ administration
    async def promote_to_admin(self, raw_email: str) -> None:
        """Operator action (scripts/create_admin.py). There is deliberately no HTTP route that grants admin."""
        email = normalize_email(raw_email)
        async with self._sessions() as db:
            result = await db.execute(update(User).where(User.email == email).values(role="admin"))
            if result.rowcount == 0:  # type: ignore[attr-defined]
                raise NotFound("No user with that email.")
            await db.commit()

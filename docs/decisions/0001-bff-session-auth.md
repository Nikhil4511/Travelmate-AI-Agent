# ADR 0001: BFF session authentication (approved by the project owner)

Status: accepted. Implemented in Phase 3 (see Addendum at the end).

## Decision
- **Streamlit is a backend-for-frontend (BFF).** The browser never receives an access token or API secret, and no
  JavaScript can read one. Streamlit's server calls FastAPI over the internal network.
- **Session-only login first**, with **server-managed sessions**. FastAPI owns authentication and authorization; every
  protected endpoint is checked on the backend. Hiding a button is never authorization.
- **Session design (Phase 3):** opaque random session id (>= 256 bits from `secrets`), stored only as a hash
  (`auth_sessions`: user, created, last_seen, idle and absolute expiry, revoked_at, user-agent hash). Idle timeout plus
  absolute lifetime. Logout and password change revoke server-side. Session id rotates on login and privilege change.
- **Cookies where applicable:** any cookie we set is `HttpOnly; Secure; SameSite=Strict`, `Path` scoped, no domain
  widening. Cookie-authenticated state-changing endpoints require CSRF protection (Origin check + double-submit token).
  Streamlit<->FastAPI calls use an `Authorization` header from server-side state, which browsers never attach
  automatically, so they are outside classic CSRF.
- **Extensible:** authentication sits behind a `SessionStore`/`Authenticator` interface, so rotating refresh tokens,
  JWT access tokens, remember-me or OAuth can be added without touching routes or agents.
- **Passwords:** Argon2id, generic login errors (no user enumeration), rate limit and lockout/backoff on repeated
  failures, single-use expiring reset tokens stored hashed.

## Known limits (to verify in Phase 3, not assumed)
- A full browser reload starts a new Streamlit session, so session-only login means signing in again. "Remember me"
  needs an HttpOnly cookie set by FastAPI on the same origin via the reverse proxy; whether Streamlit can read it
  (`st.context.cookies`) in the pinned Streamlit version must be tested first.
- `Secure` cookies over plain `http://localhost`: browser behaviour differs; test Chrome, Edge and Firefox before
  relying on it in development. Production runs behind HTTPS.

## Addendum (Phase 3 implementation notes)
- Sessions are sent as `Authorization: Bearer <opaque token>` from the Streamlit server; the token is stored server-side
  in Streamlit session state and never reaches browser JavaScript. Cookies are ignored by the API on purpose (no CSRF surface).
- The API sees only Streamlit's IP, so the end-user IP comes from the right-most `X-Forwarded-For` entry, and only when
  `TRUST_FORWARDED_FOR=true` (safe only while the API is unreachable except through the BFF).
- Registration returns 409 for a duplicate email (existence leak accepted for usability; bounded by the per-IP limit).
  Login failures are uniform (same 401 message and equalised timing).
- Lockout (5 failures / 15 min) can be used to lock a known account temporarily; accepted trade-off.
- No HTTP route can create an admin; `scripts/create_admin.py` promotes an existing user.
- Password reset needs an email provider before production; today the link is logged only in development.
- Migrations live in `backend/migrations/` rather than the root `migrations/` from Phase 1.
- Refresh tokens remain a future option: sessions are already server-side and revocable.

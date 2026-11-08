# ADR 0001: BFF session authentication (approved by the project owner)

Status: accepted. Implemented in Phase 3. Nothing here is built yet.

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

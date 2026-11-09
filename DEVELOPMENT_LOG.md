# DEVELOPMENT_LOG

## Phase 1: Requirements and Architecture: COMPLETE
`docs/architecture/PHASE1_ARCHITECTURE.md` (16 deliverables). Approved by moving to Phase 2.

## Phase 2: Environment and Foundation: COMPLETE except Docker (BLOCKED, see below)

### Decisions taken (user did not answer the six Phase 1 questions; recommended defaults used)
- Session-only login first; remember-me cookie later. Separate `requirements.txt` per service. ARQ worker container.
- ADK runs **in-process** (see compatibility result); the `adk_service/` fallback is not needed.
- Flight/hotel providers: `demo` only for now (labelled), real provider chosen in Phase 8.

### Dependency compatibility result (Python 3.12, resolved with uv, installed and imported)
fastapi 0.162.2, pydantic 2.14.3, langchain 1.4.9, langgraph 1.2.20, langgraph-checkpoint-postgres 3.2.0,
google-adk 2.14.0, litellm 1.108.x, openai 3.46.0, langchain-openai 1.7.4, sqlalchemy 2.1.8, alembic 1.20.1,
arq 0.28.0, redis 5.3.1, structlog 26.1.0, streamlit 1.67.0. `uv pip check`: compatible.
`scripts/check_compat.py` confirms the classes we rely on exist and import together in ONE environment:
`google.adk.models.lite_llm.LiteLlm`, `google.adk.runners.Runner`, `langgraph.types.interrupt`,
`langgraph.checkpoint.postgres.aio.AsyncPostgresSaver`. Not yet exercised end to end (that is Phase 7).

### Incident: earlier work was overwritten (disclosure)
`/home/claude/travelmate-ai` already contained an earlier Phase 2 pass (7 Nov 16:04-16:15) when this pass began.
Because the folder was not a git repository and I created directories with `mkdir -p` without listing it first,
I **overwrote** these earlier files before noticing: `backend/app/core/{config,exceptions,logging}.py`,
`backend/app/main.py`, `backend/app/api/routes/health.py`, `backend/tests/conftest.py`
(and possibly `backend/requirements.in`, `requirements-dev.in`, `frontend/requirements.in`).
The originals are not recoverable. They were **rebuilt to the contract defined by the surviving files**
(`core/error_handlers.py`, `middleware/request_context.py`, `services/health.py`, `tests/unit/test_api_basics.py`,
`tests/integration/test_health_and_worker.py`, `frontend/*`) and every surviving test passes, but the rebuilt
files are NOT guaranteed identical to the originals. Duplicates I created were removed (extra venvs, pytest.ini,
a second lock file, a second security middleware). **Action: initialise git now** so this cannot recur.

### Files created or rebuilt in this pass
`backend/app/core/{config,exceptions,logging}.py`, `backend/app/main.py`, `backend/app/api/routes/health.py`,
`backend/app/database/session.py`, `backend/tests/conftest.py`, `backend/tests/unit/{test_config,test_logging}.py`,
`backend/requirements{,-dev}.in`, `frontend/requirements.in`, `scripts/check_compat.py`, empty package `__init__.py`
files for the Phase 1 folder tree. Earlier-pass files kept untouched: worker, Dockerfiles, docker-compose.yml,
.env.example, scripts/generate_env.py, frontend app/components/templates/static/tests.

### Fixed bug (found by a test)
Structured log fields named `token`/`password`/etc. were only redacted when their *value* matched a pattern, so
`log.info("x", token="abc123")` leaked. Now redacted by field name as well (`core/logging.py`). Covered by
`tests/unit/test_logging.py`.

### Tests executed (real results)
- Backend `pytest`: **28 passed** (config validation, logging redaction, error envelope, request-id, security headers,
  CORS, HSTS-only-in-prod, docs-off-in-prod, readiness against REAL PostgreSQL 16 and REAL Redis, degraded states,
  no credential leakage, ARQ worker running a job through real Redis).
- Frontend `pytest`: **19 passed**.
- `ruff check` backend and frontend: clean. `mypy app`: clean (38 files).
- Live smoke (real Postgres + Redis + uvicorn factory + ARQ worker + Streamlit): /health 200, /health/ready 200,
  Redis stopped -> 503 degraded with exception class only, `arq --check` exit 0, Streamlit health ok, no secrets in logs.

### BLOCKED / not verified
- **Docker Compose: BLOCKED.** No Docker daemon in this sandbox, so `docker compose up`, image builds, the
  non-root/read-only container settings and container healthchecks were NOT run. Must be verified on a machine with Docker.
- Live OpenAI, LangSmith and travel-provider calls: not applicable yet (no credentials, later phases).

### Known issues
- `pip-audit`: backend lock has `filelock 3.32.7` with 13 advisories, fixed only in 4.x, but `litellm` pins
  `filelock<4.0`. Upgrading would contradict litellm's metadata, so it is NOT done. Decide in Phase 13: wait for a
  litellm release, or override and test. Reachability of the advisories has not been assessed. Frontend lock is clean.
- Unhandled-500 responses come from Starlette's outermost handler and therefore lack security headers / X-Request-ID
  header (the request id is still in the body).
- Backend has no `psycopg`-based checkpointer wiring yet (Phase 6).

### Next step: Phase 3 (Authentication and Database)
Models, Alembic migrations, Argon2id registration/login, JWT access + rotating refresh tokens, RBAC, ownership-checked
repositories, IDOR and brute-force tests.

---

## Phase 2, addendum (after owner decisions of 8 Nov)

### Owner decisions applied
1. BFF session auth approved (session-only first, server-managed, HttpOnly/Secure/SameSite cookies where applicable):
   `docs/decisions/0001-bff-session-auth.md`. Not implemented until Phase 3.
2. Separate requirements per service + worker container + Compose: already in place; `docker compose config -q` valid,
   5 services (postgres, redis, worker, backend, frontend).
3. No flight/hotel accounts: provider-independent layer built (`schemas/provider.py`, `schemas/travel.py`,
   `services/{flights,hotels}/{base,demo}.py`, `services/registry.py`). Demo data is labelled DEMO, has a mandatory
   disclaimer, no booking URL, no rating. A configured-but-unimplemented provider raises ConfigError (no silent demo fallback).
4. ADK: tested with LiteLLM (below). Fallback is planned only: `adk_service/README.md`, `SpecialistAgent` Protocol in
   `agents/adapters/base.py`, `ADK_MODE` / `ADK_SERVICE_URL` settings (default `in_process`).
5. Windows 11 / PowerShell / Docker Desktop: `docs/DEVELOPMENT_WINDOWS.md`, `.gitattributes` (LF for container files).
6. Local Compose first, VPS-portable.

### Bug found by the new ADK test (missed by the import-only check)
`litellm` imports its MCP handler on every tool-calling request but declares `mcp` only as an optional extra, so any ADK
agent with function tools failed with `No module named 'mcp'`. Fix: `mcp>=2.2.0,<3` added to `backend/requirements.in`,
lock regenerated with existing pins preserved (added only mcp, mcp-types, sse-starlette, psycopg-binary; no version changed).

### Corrections to earlier statements
- I wrote that a CI workflow was present in `.github/`. It is not: `.github/workflows/` is empty. CI is still to do (Phase 14).
- The Windows guide first said `pip install -r requirements-dev.txt` alone; that file holds dev tools only. Fixed to install both.

### Tests executed (real results)
- Backend: **42 passed** (+14: provider layer, specialist adapter, ADK+LiteLLM integration). Also **42 passed in a clean
  venv built only from `requirements.txt` + `requirements-dev.txt`**.  Frontend: **19 passed**.
- ADK + LiteLLM (offline, local fake OpenAI-protocol server): real ADK Runner -> LiteLlm -> OpenAI wire format, function-tool
  round trip, correct model name and auth header. 
- `ruff`, `mypy` (46 files): clean. `docker compose config -q`: valid.

### BLOCKED (cannot be verified in this sandbox)
- **Real OpenAI + ADK + LiteLLM:** no key here (`.env` has an empty `OPENAI_API_KEY`). Run `python scripts\live_openai_check.py`
  on your machine. Exit 2 = BLOCKED, 0 = passed, 1 = a check failed (then we build `adk_service/`).
- **`docker compose up` / image builds / container healthchecks / Windows commands:** no Docker daemon, Linux only.

### Known issues (unchanged)
- `filelock 3.32.7` advisories (fix needs 4.x; litellm pins <4). Frontend lock clean.
- Unhandled-500 responses lack security headers / X-Request-ID header (id is in the body).
- Nothing committed to git yet (repo initialised, no commits).

---

## Phase 3: Authentication and Database: COMPLETE in the sandbox (Docker image/compose path NOT run)

### Built
- **Database:** 19 SQLAlchemy 2.x models, Alembic migration `0001_initial_schema` (autogenerated, then reviewed), UUID PKs,
  `NUMERIC(12,2)` money, DB-level CASCADE/SET NULL, CHECK constraints, unique `lower(email)`, partial unique indexes.
- **Auth:** registration, login, logout, logout-all, password change, password reset (hashed single-use 30-minute
  tokens), Argon2id, opaque server-side sessions (HMAC-hashed in `auth_sessions`, idle + absolute expiry, revocable),
  account lockout, per-account and per-IP rate limiting (fails closed if Redis is down).
- **Authorization:** `TripRepository` scopes every query by `user_id`; non-owner and missing both return the same 404.
  Admin role exists but no HTTP route grants it (`scripts/create_admin.py` only). Mass assignment blocked (`extra=forbid`).
- **Hardening added this phase:** request body size limit (413, also for chunked bodies), log redaction by field name.

### Test evidence (run in this sandbox, real PostgreSQL 16 + Redis processes, no mocks of either)
- Backend: **191 passed**. Frontend: **19 passed**. `ruff check`: clean. `mypy` (63 files): clean.
- Includes: migration up/down/drift, DB constraints, rate limiting, auth API, trips API, and a security suite (IDOR with
  identical-404 checks, a route-walk that fails if any new route lacks authentication, RBAC, forged and tampered tokens,
  session fixation, SQLi/XSS payloads, oversized/deep JSON, wrong methods, no tracebacks, CORS).
- `docker compose config -q`: valid. Secret scan: only the deliberate fake key in `test_logging.py`.
- `pip-audit`: only the known `filelock` advisories (see Known issues).

### Bugs found by the tests and fixed
- PATCH /trips returned 500 (async session could not lazy-load the DB-generated `updated_at`): now refreshed after commit.
- No request body limit existed: added `BodySizeLimitMiddleware`; first version was defeated because FastAPI converts an
  exception raised during body read into a 400, so the middleware now flags the overflow and replaces the response.
- Email local part accepted `<script>`: replaced with an atext pattern applied with `fullmatch`.
- Log redaction missed structured `token=` fields: now also redacts by key name.

### Decisions and trade-offs (also in ADR 0001 addendum)
- Registration returns 409 for an existing email (reveals existence; chosen for usability; the per-IP limit bounds enumeration).
- Lockout can be used to annoy a known account (15 min); accepted, mitigated by the per-IP limit.
- Migrations live in `backend/migrations/` (Phase 1 planned a root `migrations/`; the empty root directory was removed).
- `trips.destination_name` (NOT NULL) added beside nullable `destination_id`.

### BLOCKED / NOT verified
- **Docker path for migrations:** Dockerfile now copies `alembic.ini` + `migrations/`, and the compose backend runs
  `alembic upgrade head` before uvicorn. This is **untested** (no Docker daemon here). Migrations themselves were tested
  against a real PostgreSQL process.
- **Password-reset email cannot complete in production:** only `LogOnlyEmailSender` exists (links are logged in
  development only). A real email provider is needed before launch.
- Real OpenAI check and Docker Compose remain NOT RUN (table below).

### Known issues
- `filelock 3.32.7` advisories (fix needs 4.x, litellm pins <4).
- `TRUST_FORWARDED_FOR=true` is set in compose because the API port is bound to 127.0.0.1 and only Streamlit calls it.
  Re-evaluate behind any other proxy: a spoofable header would defeat the per-IP limits.
- Unused leftover settings: `ACCESS_TOKEN_TTL_MINUTES`, `REFRESH_TOKEN_TTL_DAYS` (kept for the future refresh-token option).
- Phase 3 is not committed yet; Phase 4 waits for approval.

---

## PENDING LOCAL VERIFICATION (NOT PASSED: owner has not run these yet)

Phase 2 is committed with these two checks still open. They must not be treated as passed until the project owner
runs them on their own machine and reports success.

| # | Check | Command (Windows PowerShell) | Pass criterion | Status |
|---|---|---|---|---|
| 1 | Real OpenAI + LangChain + Google ADK + LiteLLM | `python scripts\live_openai_check.py` (needs `OPENAI_API_KEY`, `OPENAI_MODEL_FAST` in `.env`) | exit 0, two `OK` lines | **NOT RUN** |
| 2 | Docker Compose stack (now also runs migrations at backend start) | `docker compose up --build -d`, then `Invoke-RestMethod http://localhost:8000/health/ready` | all 5 services up/healthy; ready status with database and redis ok | **NOT RUN** |

If #1 fails with an ADK/LiteLLM error, build `adk_service/` (see its README). If #2 fails, send the exact error output.
Only offline/local-process evidence exists today (fake OpenAI-protocol server; real PostgreSQL and Redis processes run
directly, not in containers).

Phase 3 is finished in the sandbox and waits for the owner's review/commit approval. Phase 4 has not started.

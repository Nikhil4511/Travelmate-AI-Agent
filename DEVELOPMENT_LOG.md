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

## Phase 4: OpenAI and LangChain: COMPLETE offline (real-OpenAI behaviour NOT verified, needs your key)

### Built
- **LLM gateway** (`app/llm/`): the only place that talks to OpenAI. Tiered models (fast/reasoning from env), our own bounded
  retries with jittered backoff (SDK retries disabled so they are counted), hard per-call deadline, typed errors, per-run
  token budget checked before each call, usage accounting (estimated and flagged when the provider reports none).
- **Structured outputs:** strict `response_format=json_schema` built from the Pydantic model, parsed by us, ONE repair round
  trip that shows the model field paths and rules but never the rejected values; refusals and truncated answers are not repaired.
- **Prompt templates** (`app/agents/prompts/`): versioned files `templates/<name>.vN.md`, tag `name@vN#hash` for logs/traces,
  safety preamble always prepended, variable values never parsed as templates, `untrusted()` delimits external text and
  cannot be closed from inside. Path traversal in prompt names blocked.
- **Tools** (`app/tools/travel.py`, `app/llm/tool_loop.py`): `search_flights`/`search_hotels` over the provider layer
  (read-only). Model-made arguments are validated by the provider query models; errors go back to the model without echoing
  values; provenance and demo disclaimer survive into the tool output, which is wrapped as untrusted data. The loop caps
  steps and calls per step, refuses unknown tools and oversized arguments, shares the run budget, and survives a crashing tool.
- **Error handling:** `LLMError` family with `retryable`; provider messages are never copied into user-facing text.
- Config: `OPENAI_BASE_URL` (https required in production), `LLM_MAX_OUTPUT_TOKENS`; LLM env passed through compose.
- Note: these files existed uncommitted in the working tree when Phase 4 began (written after the Phase 3 commit). I reviewed them,
  found no tests, and added the tests below.

### Test evidence (run here)
- Backend **271 passed** (was 191), frontend 19 passed. `ruff`, `mypy` (70 files), `pip check`: clean.
- New: prompts (27), gateway/errors/intent (32), tools and loop (15), config (1), and 5 wire-level tests where the real
  `ChatOpenAI` talks HTTP to a local OpenAI-protocol server (strict schema and auth header sent, 429 retried exactly 3 HTTP
  calls, 401 not retried, tool schemas sent, tool results returned).
- Mutation check: breaking the retry predicate and removing the tool-output wrapper each made tests fail.
- Found and fixed: test pollution (structlog bound to a closed captured stdout) now reset around every test.

### Real OpenAI verification: PASSED by the owner (2026-11-10, Windows 11)
- `scripts/live_openai_check.py`: LangChain structured output, ADK+LiteLLM tool call, gateway strict structured output
  (468+193 tokens, origin left empty and listed as missing), gateway tool loop (2 rounds, demo label kept). Model `gpt-6-luna`.
  I did not run this myself (no key in the sandbox); this is the owner's output.

### Windows install fix (found by the owner)
- The lock files were compiled on Linux, so `uvloop==0.23.0` had no platform marker and `pip install` failed on Windows
  (uvloop has no Windows build). Regenerated all three locks with `uv pip compile --universal`: no package versions changed;
  `uvloop` is now marked non-Windows, and `colorama`/`pywin32`/`tzdata` appear for Windows. Frontend `requirements.in`
  regained `pytest` (the old lock had it, the `.in` had lost it). Verified here only by a dry-run resolve with
  `--python-platform windows --only-binary :all:` (binary wheels exist for every pin); NOT yet installed on a real Windows machine.
- Regenerate with: `uv pip compile requirements.in --universal --python-version 3.12 -o requirements.txt`.

### Setup lesson (2026-11-11)
Python 3.15 made `pip install` fail (`litellm==1.108.2` needs <3.15). The project requires Python 3.12; `.python-version` and a startup check were added.

### NOT verified
- `temperature` is deliberately not sent (reasoning models reject it).
- Nothing calls the gateway from an HTTP route yet; agents arrive in Phase 5. Phase 4 is not committed.

---

## Phase 5: Individual Agents: built and unit-tested offline; real-model behaviour of the three LLM agents NOT verified

### Design rule (the interview answer)
The LLM does language and judgement (Coordinator, Destination Research, Itinerary). Plain Python does facts and arithmetic
(Flights, Hotels, Weather, Local Discovery, Budget, Critic, Final). So "never invent prices/ratings/availability" and "no
LLM arithmetic" are enforced by code and tests, not by prompt wording. Each agent returns `AgentResult` (status OK /
NEEDS_INPUT / FAILED, user-safe error, warnings, token usage) and turns expected failures into a FAILED result instead of crashing.

### The ten agents (`backend/app/agents/`)
1. **Coordinator**: model extracts `TripIntent`; missing/invalid items (past dates, end before start, >90 days) and the
   clarification questions are decided in Python, so the model cannot skip a question. Defaults are shown as assumptions.
2. **Destination Research**: model knowledge only; `grounding="model_knowledge_unverified"` and `sources=[]` are set by code;
   links and long output are rejected. Real cited research needs a search provider (later phase).
3. **Flights**, 4. **Hotels**: provider data ranked in Python; provenance, demo disclaimer, absent ratings/links preserved;
   totals computed with Decimal. 5. **Weather**: suitability rules; forecasts kept apart from climate averages.
6. **Local Discovery**: places from a provider, nearness by haversine. 7. **Budget**: Decimal arithmetic, stated basis per line,
   placeholder allowances labelled ESTIMATED, incomplete when a component or currency conversion is missing, savings computed.
8. **Itinerary**: model proposes using only discovered place ids; Python rules check ids, opening hours, overlaps, travel
   feasibility, links and prices in text; one correction round (codes only), then FAILED rather than pass a bad plan.
9. **Critic**: deterministic checks, verdict approve/revise/blocked, code-generated revision requests.
10. **Final Response**: assembles the `TravelPlan` JSON (schema-validated round trip); the summary is a template over validated
   values; demo data, unverified research and Critic findings are carried into `warnings`/`data_sources`.
New contracts: weather/discovery providers and a currency converter, each with a labelled DEMO implementation (no real
providers yet, so no live weather/places/exchange rates exist). Cross-currency budgets fail visibly without a converter.

### Test evidence (run here)
- Backend **378 passed** (was 271); ruff and mypy (92 files) clean. Agent tests: foundations 11, deterministic 34, LLM 42,
  critic/final 20, including a chained run of all ten agents (no LangGraph yet) producing a valid labelled plan.
- Bugs the tests found and fixed: budget reported an unconvertible flight twice (double conversion); a test of mine used the
  wrong error code name; the first rounding test did not actually round.
- Mutation checks: removing the travel-feasibility rule, the URL rejection, the over-budget check and half-up rounding each
  made tests fail (the rounding mutation was first NOT caught; the test was strengthened and re-verified).
- Offline harness: the new live check (check 5) ran green against a local replay server. That only proves the script is
  wired correctly; it says nothing about the real model.

### NOT verified
- Whether the real OpenAI model produces schema-valid destination briefs and rule-valid itineraries (strict schemas with enums,
  nested arrays and nullable fields are new). Run `python scripts\live_openai_check.py`: check 5 covers it. A failure here
  may need prompt or schema changes, not just retries.
- All weather, places, flights and hotels are DEMO data. No real providers exist yet.
- LangGraph orchestration, revision loops, persistence of runs and agent logs, and the API endpoint are Phase 6 or later.
- ADK is not used by any agent yet (the roadmap puts ADK specialists in a later phase).
- Phase 5 is not committed.

---

## Phase 6: LangGraph orchestration: built and tested offline with a REAL PostgreSQL checkpointer; real-model run NOT done

### Built (`backend/app/agents/langgraph/`, `backend/app/services/planning.py`)
- **Typed shared state** (`PlanState`): JSON-compatible dicts only, so every checkpoint serialises and a different process can resume it.
- **Supervisor architecture**: a rule-based supervisor node (pure function `decide(state)`, NOT an LLM) picks the next node(s);
  every worker returns to it. Independent research (destination, flights, hotels, weather, discovery) fans out **in parallel**.
- **Conditional routing + revision loop**: Critic verdict `revise` sends the workflow back to the Itinerary agent with
  code-generated requests, at most `MAX_REVISIONS` (default 2). `OVER_BUDGET` never loops: re-planning cannot make the
  already-cheapest options cheaper, so it is reported instead. A real-forecast weather conflict is now a Critic error (fixable
  by a re-plan); a conflict with climate averages stays a warning.
- **Failure isolation**: per-attempt timeout (`NODE_TIMEOUT_SECONDS`), bounded retries with exponential backoff for transient
  codes only, then the stage is marked failed and the run continues degraded; the plan can then never be `complete`.
  Programming errors are not swallowed.
- **Human-in-the-loop**: missing information triggers `interrupt()`; the run waits (state in the checkpoint) and resumes with
  the traveller's answer; clarification rounds are capped at 3; answers are length-capped.
- **Persistence**: LangGraph PostgreSQL checkpointer (LangGraph owns its tables via `setup()`, not Alembic);
  `PlanningRunner` writes `planning_runs` (status, revisions, tokens) and one `agent_execution_logs` row per attempt (resume-safe,
  no duplicates), enforces trip ownership (foreign/missing runs give the identical 404), a per-user daily run limit and a
  whole-run timeout. Token budget is carried in state so it survives a restart.

### Test evidence (run here)
- Unit: 27 workflow tests (supervisor table, happy path order, true parallelism proven with a 4-party barrier, HITL pause/resume,
  clarification cap, retries/backoff, timeouts, degraded plans, revision loop and its cap, over-budget, token budget).
- Integration, real PostgreSQL checkpointer: 9 tests (run records and logs, restart-safe resume with a brand-new process,
  ownership, resume only while waiting, daily limit, run timeout, bug not swallowed).
- Mutation checks caught: revision cap removed, retries removed, parallel fan-out serialised, duplicate log writes, in-memory saver
  instead of PostgreSQL.
- Design gap found while writing tests: itinerary rules already run inside the Itinerary agent, so the Critic could never trigger a
  revision. Fixed by making forecast-based weather conflicts a Critic error.

### NOT verified
- (Resolved) Real-model checks 5-6 passed on the user's machine. Still unexercised live: the revision loop, HITL and retries (covered offline only), and a happy-path run only.
- No HTTP endpoint or worker job runs the graph yet (Phase 9 integration); the Streamlit UI cannot start a plan yet.
- Plans are held in the checkpoint; writing them into `itineraries` tables comes with the API integration.
- Windows outside Docker: psycopg async needs the selector event loop (see docs/DEVELOPMENT_WINDOWS.md). Containers are Linux.
- Docker Compose is still NOT RUN. Phase 6 is not committed.

---

## Phase 7: Optional Google ADK specialist (Destination Research) behind an adapter

### Built
- `adapters/adk_specialist.py`: in-process ADK `LlmAgent` via LiteLLM, behind the `SpecialistAgent` Protocol. Fresh agent and
  in-memory session per call (nothing leaks between users/runs); no tools unless an allow-list is passed; instruction passed as a
  callable so `{braces}` are not treated as ADK state placeholders; final text must be ONE JSON object; provider errors mapped to the
  same typed `LLMError` codes as the LangChain path, so retry behaviour is identical.
- `destination_adk.py`: same prompt, same `DestinationDraft` validation (no links, bounded lists), same code-set `grounding`/`sources`
  and "unverified" label as the gateway path. ADK tokens count against the same run budget.
- `ADK_ENABLED` (default false) switches Destination Research to ADK via `GraphDeps.destination_specialist`.
  **No silent fallback**: an ADK failure is a failed stage (plan `partial`), visible in the run log; the gateway is not used behind the scenes.
- `ADK_MODE=service` (separate `adk_service/` container) is deliberately NOT built: ADK ran fine in-process (offline tests and the
  user's live check 2), so the trigger in `adk_service/README.md` has not fired. The factory raises a clear error for it.

### Test evidence (run here)
- 10 ADK adapter tests (real ADK Runner + LiteLLM against a local OpenAI-protocol server; fresh sessions; JSON parsing; link rejection;
  bad output is a typed failure; auth error text never leaks; budget blocks before any request; missing destination asks the user)
  and 2 workflow tests (ADK path used when configured, gateway path unchanged, no hidden fallback).
- Full backend suite 429 passed; ruff, mypy (102 files), pip check clean.
- Dry-run of live check 7 against a local fake server caught a real script bug (`result.error_code` vs `result.run.error_code`), fixed.

### NOT verified
- Live check 7 (`OK  adk destination:`) against the real model: NOT RUN (the script now prints seven `OK` lines).
- ADK-mode behaviour inside the full workflow with the real model; `ADK_MODE=service`.

---

## Phase 8: Real providers (Open-Meteo weather, OpenStreetMap places), demo flights/hotels, presentation guard

### Built
- `ExternalApiClient` (timeouts, bounded retries/backoff, Retry-After, size cap, spacing, typed errors), `JsonCache` (Memory/Redis,
  stale-if-error, fails open), geocoding chain (Open-Meteo geocoder -> Nominatim, 1 req/s), `OpenMeteoWeatherProvider`
  (real forecast <= 16 days; later days are climate averages labelled `climate_normal`/`estimated`), `OpenStreetMapDiscoveryProvider`
  (Overpass, mirror failover, query built only from numbers, no invented ratings/prices, ODbL attribution), `registry.py`
  selection (`WEATHER_PROVIDER`, `DISCOVERY_PROVIDER`; a configured-but-unbuilt provider is a ConfigError, never silent demo),
  `graph_factory.build_graph_deps`.
- Flights and hotels remain DEMO. `app/schemas/presentation.py`: `price_display()` withholds demo amounts ("Sample data (not a real
  price)"), fails closed on unknown provenance, labels estimates and shows cache age; `data_badges()` for the UI.
  A full demo plan is tested to expose no real-looking flight/hotel price; mutation check (guard removed) fails 3 tests.
- `scripts/live_provider_check.py` (no keys needed): geocoding, forecast, climate averages, places, cache, demo labels.
- Docs: `docs/PROVIDERS.md`, `.env.example`.

### Test evidence (run here)
- Provider tests use LOCAL fixtures shaped like the documented API JSON (they prove parsing, errors, caching, failover, labelling).
  They do NOT prove the real services still answer that way. Request parameters were cross-checked against the official
  Open-Meteo docs (`daily` names, `start_date`/`end_date`, `timezone`).
- Full backend suite 517 passed; ruff, mypy (114 files), pip check clean. Tests may now exceed 120 columns (aligned comments).

### NOT verified
- **Live provider check against the real internet: NOT RUN.** The sandbox blocks these hosts (script exits 2 = BLOCKED, confirmed).
  Run `python scripts\live_provider_check.py` on your machine.
- UI display of badges/attribution: the Streamlit pages come in the frontend phase; the helpers and rules exist now.
- Currency conversion is still demo/identity (not part of this phase). No flight/hotel API was built (no credentials).

---

## Phase 9: Budget, itinerary geography, Critic loop quality (programmatic evals)

### Built
- **Real currency**: `FrankfurterConverter` (ECB reference rates, free, no key; 6 h cache; expired saved rate used and labelled when the
  API is down; no rate = not converted, budget incomplete). Budget notes now state rate, date and source once per currency pair.
  `CURRENCY_PROVIDER=frankfurter|none`; wired through the registry and `build_graph_deps`.
- **Itinerary geography** (`itinerary_geography.py`): per-day route km, estimated travel minutes, longest hop, and the SHORTEST possible
  order of the same stops (exact up to 7 stops, nearest-neighbour beyond). New Critic codes: `ZIGZAG_ROUTE` (warning >= 1.5x best and
  >= 3 km wasted; error >= 2x and >= 10 km), `HEAVY_TRAVEL_DAY` (> 150 min, warning), `DAY_TRAVEL_TOO_LONG` (> 240 min, error). Errors
  are fixable by a re-plan and the request text names the better order (place ids only). `CriticReport.geography` carries the numbers for the UI.
- **Evals** (`backend/tests/evals/`): 18 labelled Critic scenarios (expectations written from the rules, not copied from output):
  error-code precision and recall must both be 1.00; plus revision-convergence evals (zigzag repaired in exactly one revision; a model
  that keeps zigzagging stops at the cap with a partial plan; rule defects are corrected inside the Itinerary agent or never shipped).
- Finding while writing evals: rule defects (overlap, hours, unknown ids, links) never reach the Critic because the Itinerary agent
  already checks them with one correction round; the Critic loop only matters for whole-plan defects (weather, route geography).
  The tests were rewritten to say so instead of pretending the loop handles them.

### Test evidence (run here)
- Full backend suite 574 passed; ruff, mypy (116 files), pip check clean.
- Mutation checks that the evals caught: travel limit loosened, zigzag threshold loosened, zigzag code removed from the fixable set,
  GEO_SPREAD disabled, revision feedback to the Itinerary agent removed.
- Frankfurter tests use fixtures shaped like the documented v1 response; the live check (step 6) tests the real service.

### NOT verified
- Live provider check (now includes currency): NOT RUN here (hosts blocked). Frankfurter v1 is documented as deprecated; its
  real response is untested until you run `python scripts\live_provider_check.py`.
- Budget allowances for food/activities/transport are still PLACEHOLDER estimates, not destination-specific (no real data source yet).
- Distances are straight-line estimates; there is no routing provider (OpenRouteService needs a key).
- Quality of the REAL model's itineraries is measured only by the live checks' single runs, not by an eval over many runs.

---

## Phase 10: Streamlit frontend (14 pages)

### Built
- Router app (`frontend/app.py`) with a role-aware nav: visitors see Home and Sign in; "Sample trip" preview adds the plan pages;
  signed-in users see Dashboard, New trip, plan pages, Saved trips, Profile; Admin only for the admin role.
- Pages: landing, auth (sign in, register, forgot/reset), dashboard, 4-step create-trip wizard, planning workspace, destination
  explorer, flights and hotels (sort/filter), itinerary (copy as text), map (folium, straight-line stops), budget (plotly),
  assistant (input disabled), saved trips (list, duplicate, delete, PDF disabled), profile, admin.
- BFF session only: the token lives in Streamlit server-side session state; a full page load starts a new session.
- Presentation rules mirrored in `frontend/utils/presentation.py`; demo amounts are never shown ("Sample data (not a real price)").
  `backend/tests/unit/test_frontend_presentation_parity.py` keeps the mirror identical to the backend module.
- `frontend/sample_data/sample_plan.json` is generated by the real workflow with demo providers and a scripted model
  (`scripts/generate_sample_plan.py`) and validated against `TravelPlan` by a backend test. Every sample page says it is a sample.

### Verified (executed here)
- Frontend: 44 tests passed (AppTest for every page, plan helpers, demo-price withholding). ruff clean.
- Backend: 723 passed, ruff and mypy clean (includes parity + sample-plan schema tests).
- Playwright e2e (`python e2e/stack.py`, real PostgreSQL + Redis + FastAPI + Streamlit, no mocks): 9/9 flows passed:
  landing and sample preview, 7 sample plan pages without demo prices, register, create trip via wizard, saved trips
  (list, duplicate, delete), sign out, wrong-password, mobile (390px, no horizontal scroll), dark mode.
  Screenshots are in `e2e/screenshots/`.
- Bugs the browser run found and fixed: `info_card` macro crashed on the wizard review step (missing `accent` default);
  desktop nav labels were truncated (CSS selector never matched); secondary buttons unreadable in dark mode.

### NOT verified / known limits
- Plan pages for REAL trips show "not available yet": the runs/plan/chat/export API is Phase 11, so only the sample plan renders.
- Assistant chat, Regenerate, PDF export, Admin usage metrics are placeholders (disabled or "Not collected yet").
- Streamlit's base theme is light: in dark mode text inputs stay light. No custom component theming beyond tokens.
- Not tested in Firefox/Safari. No accessibility audit beyond labels and contrast spot checks.
- `pip check` in the sandbox frontend venv reports a camelot-py/pypdf conflict from a tool installed in the sandbox, not in requirements.txt.
- Docker Compose, live provider check and ADK live check remain NOT RUN (see table).

---

## Phase 11: runs API, worker, polling, chat

### Built
- Migration `0002`: `planning_runs` now stores the outcome (plan, plan_status, questions, warnings, reason) so the API never loads the graph.
- `PlanningRunner` split: `create_run` (ownership, daily limit, one active run per trip), `execute` / `execute_resume` (worker),
  `queue_answer` (double submit gives 409), `mark_failed`. A replayed job returns the stored outcome instead of re-running.
- `app/services/queue.py` (`ArqQueue`, lazy connection; outage gives a clear 503 and the run is marked failed, not stuck).
- Worker jobs `run_planning` / `resume_planning`: never re-raise (failure is recorded with a generic reason, no retry, no double token spend).
- API: `POST /trips/{id}/runs` (202), `GET /trips/{id}/runs/latest`, `GET /runs/{id}`, `POST /runs/{id}/answer` (202),
  `GET /trips/{id}/plan`, `GET|POST /trips/{id}/chat`. All ownership-scoped (other users get 404). 503 when LLM_ENABLED is off.
- Chat grounded in the saved plan only (`trip_chat.v1` prompt). Demo money values are never put in the prompt. 20 messages/min/user.
- Frontend: Planning page starts a run, polls every 3 s (`st.fragment`), shows the traveller's questions, then the result;
  the plan pages read the real plan; the Assistant page is live for planned trips (output shown as plain text).

### Verified (executed here)
- Backend 741 passed (14 new API/worker integration tests on real PostgreSQL + Redis + a real ARQ worker; scripted chat model),
  ruff and mypy clean. Frontend 52 passed. Playwright e2e 10/10, including a real trip planned through the worker:
  start, clarifying question, answer, progress, itinerary, flights and hotels without demo prices, chat reply.
- Bug found by tests: chat messages saved in one transaction had identical `created_at`, so history order was wrong; timestamps are now explicit.

### NOT verified
- The e2e answers model calls with `e2e/fake_openai.py` (a tiny OpenAI-protocol server). It proves the app wiring, NOT model quality
  or that the real OpenAI service accepts these prompts. The real-model run through the worker is NOT RUN (needs your key).
- Providers in e2e are demo (weather/places/flights/hotels); the Frankfurter/Open-Meteo/OSM live check is still NOT RUN.
- No cancel-run endpoint, no run history list, no streaming (polling only). Chat has no cost budget beyond the rate limit.
- Docker Compose worker/API with these settings: NOT RUN.

---

## Phase 12: LangSmith tracing

### Built
- `app/observability/`: `configure_tracing` (API and worker startup), `trace_scope` (wraps each planning run and each chat message),
  `redaction.py`. Dedicated `langsmith.Client` with redaction hooks, sampling and optional endpoint.
- Settings: `LANGSMITH_ENDPOINT`, `LANGSMITH_SAMPLE_RATE`; production rejects redaction off and http endpoints.
- Gateway call metadata now includes the node name next to the prompt tag. `docs/OBSERVABILITY.md`, `.env.example`.
- `scripts/live_langsmith_check.py` (needs your key): sends a marker run, finds it through the LangSmith API, checks redaction.

### Verified (executed here)
- Backend 751 passed, ruff and mypy clean. New: 4 redaction unit tests and 6 tracing integration tests against a local capture
  server: default redaction keeps traveller text, e-mails and keys out of the payload; content mode still masks secrets/e-mails;
  disabled sends nothing even with LANGSMITH_* in the environment; an unreachable endpoint neither breaks nor slows planning;
  sampling 0 sends nothing; config rules. Mutation check: switching content hiding off made 2 tests fail.

### NOT verified
- That the real LangSmith cloud accepts and displays these traces (live check NOT RUN, needs your key).
- Redaction is pattern-based: with redaction turned OFF, names or addresses written in free text are not masked.
  Token usage display in LangSmith with hidden content is untested.
- No LangSmith datasets, online evaluators or feedback scores are wired; offline evals remain in `tests/evals`.

---

## Phase 13: security audit

Full write-up: `docs/SECURITY_AUDIT.md` (6 findings fixed, accepted risks listed).

### Verified (executed here)
- Backend 760 tests, ruff, mypy, bandit (medium+) clean. Frontend 88 tests (36 new hostile-plan tests). e2e 10/10 again after
  switching template rendering to `st.html` (screenshots checked). pip-audit: frontend clean; backend one accepted risk (filelock,
  blocked by litellm's `filelock<4` pin). Secret scan of files and git history: nothing found.
- Fixes with tests: Markdown/image injection from plan text; NUL/control characters causing 500s; hostile trip text in the model
  request; daily chat cost cap; worker refuses deleted-trip / disabled-user jobs.

### NOT verified
- No independent penetration test, no fuzzing, no load test, no Docker image scan (no Docker here), no TLS/CSP at a reverse proxy.
- Real-browser XSS/CSP behaviour was checked through AppTest and one Playwright run, not a dedicated scanner.

---

## Phase 14: deployment

Added `docker-compose.prod.yml` (only Caddy published; private network; migrate one-shot; read-only roots, cap_drop ALL, no-new-privileges, log rotation, resource limits),
`deploy/Caddyfile` (TLS, HSTS, CSP, WebSocket, no Server header), `.env.production.example` + `scripts/generate_env.py --production`,
`scripts/backup_db.sh` / `restore_db.sh`, `.github/workflows/ci.yml` (backend, frontend, audit, docker, e2e) + dependabot, `docs/DEPLOYMENT.md`.
Fixed: frontend image did not contain `sample_data/` (preview mode would have broken).
Executed in sandbox: both compose files validate; prod env passes `validate_settings`; e2e 11/11 through a real Caddy with the production Caddyfile and zero CSP violations (a CSP mutation made it fail, as intended).
NOT RUN: image builds, the full prod stack, Let's Encrypt, the CI workflow on GitHub, backup/restore scripts against a live DB.

## Phase 15: real flight and hotel prices (SerpApi / Google Flights and Hotels) + demo checkout

Amadeus Self-Service closed on 17 July 2026, so the planned Amadeus provider is not available to new developers.
Added `FLIGHTS_PROVIDER=serpapi` and `HOTELS_PROVIDER=serpapi` (key: `SERPAPI_API_KEY`, free tier 250 searches/month).
- `app/services/flights/serpapi.py`, `hotels/serpapi.py`, `serpapi.py` (shared), `flights/airports.py` (curated city -> IATA table, a 3-letter code is used as typed, an unknown city fails clearly and is never guessed).
- Results are LIVE, or CACHED_LIVE with the original time (flights 6 h, hotels 12 h) to protect the quota. A provider failure raises a typed error; it never falls back to demo data. Hotel ratings are converted from Google's 5-point scale to the plan's 10-point scale. Hotel links are the provider's own; flights have no link (a link costs another paid search).
- Round trips: Google Flights shows the round-trip fare next to the outbound flight (the note says so).
- Frontend: new "Book" page. Demo checkout (clearly labelled, no card data) and a disabled "Real payment (not available)" option.
- Executed in sandbox: 771 backend tests, ruff, mypy, bandit; 91 frontend tests. The response parsing is tested against payloads built from SerpApi's DOCUMENTED shape, not from a real response.
- NOT RUN: any live SerpApi call (no key here, host blocked). Whether Delhi/India searches return good data is unverified.

## LOCAL VERIFICATION STATUS (row 1 PASSED by owner; row 2 Docker Compose and row 3 live agents check NOT RUN)

Phase 2 is committed with these two checks still open. They must not be treated as passed until the project owner
runs them on their own machine and reports success.

| # | Check | Command (Windows PowerShell) | Pass criterion | Status |
|---|---|---|---|---|
| 1 | Real OpenAI + LangChain + Google ADK + LiteLLM + our gateway (structured output, tool loop) | `python scripts\live_openai_check.py` (needs `OPENAI_API_KEY`, `OPENAI_MODEL_FAST` in `.env`) | exit 0, four `OK` lines | **PASSED** (owner ran it on Windows 11, 2026-11-10: 4/4 OK, model `gpt-6-luna`, attempts=1 on every call) |
| 2 | Docker Compose stack (now also runs migrations at backend start) | `docker compose up --build -d`, then `Invoke-RestMethod http://localhost:8000/health/ready` | all 5 services up/healthy; ready status with database and redis ok | **NOT RUN** |
| 5 | Phase 8-9 real providers incl. currency (`python scripts\\live_provider_check.py`, no key) | same | `RESULT: all live provider checks passed` | **NOT RUN** (sandbox blocks the hosts; run on your machine) |
| 4 | Phase 7 ADK Destination Research against the real model (check 7 of the same script) | `python scripts\live_openai_check.py` (now seven `OK` lines) | last line `OK  adk destination:` | **NOT RUN** |
| 3 | Phase 5-6 against the real model (checks 5 and 6 of the same script: the LLM agents, then the whole LangGraph workflow; DEMO places/weather) | `python scripts\live_openai_check.py` (same command; now prints six `OK` lines) | exit 0, six `OK` lines, last two start `OK  agents:` and `OK  workflow:` | **PASSED on the user's Windows machine, 2026-11-11, model gpt-6-luna, Python 3.12**: all six `OK` lines + `RESULT: all live checks passed` (user-reported output). Agents: 6515 tokens, verdict approve. Workflow: status=complete, verdict=approve, revisions=0, 5787 tokens. Itinerary call took 22-29 s (3.6k output tokens). Weather/places were DEMO. |
| 6 | Phase 10 browser flows (Playwright, real PG/Redis/API/Streamlit) | `python e2e/stack.py` (set `E2E_PYTHON` to a Python with Playwright) | 9 PASS lines | **PASSED in sandbox** (9/9). NOT run on your machine yet. |
| 7 | Phase 11 planning through the real worker with YOUR OpenAI key (Docker or local: API + `arq app.workers.worker.WorkerSettings`, set LLM_ENABLED=true) | create a trip in the UI, press Plan this trip | plan appears; chat answers | **NOT RUN** (sandbox e2e used a fake model server) |
| 8 | Phase 12 LangSmith live check | `python scripts\live_langsmith_check.py` (key in `.env`) | `RESULT: all live LangSmith checks passed` | **NOT RUN** |
| 9 | Phase 13 dependency audit on your machine | `pip install pip-audit` then `pip-audit -r backend\requirements.txt` and `-r frontend\requirements.txt` | only the documented filelock finding | **NOT RUN** (sandbox result: see docs/SECURITY_AUDIT.md) |
| 10 | Phase 14 prod stack with Docker (build, migrate, TLS, backup/restore) | see docs/DEPLOYMENT.md | all services healthy, site loads over HTTPS | **NOT RUN** |
| 11 | Phase 14 CI workflow on GitHub | push the repo, open the Actions tab | all jobs green | **NOT RUN** |
| 12 | Phase 15 live flight/hotel prices with YOUR SerpApi key | set FLIGHTS_PROVIDER=serpapi, HOTELS_PROVIDER=serpapi, SERPAPI_API_KEY in backend\\.env, then `python scripts\\live_serpapi_check.py` | two `OK` lines (flights, hotels) | **NOT RUN** |

If #1 fails with an ADK/LiteLLM error, build `adk_service/` (see its README). If #2 fails, send the exact error output.
Only offline/local-process evidence exists today (fake OpenAI-protocol server; real PostgreSQL and Redis processes run
directly, not in containers).

Phase 3 is finished in the sandbox and waits for the owner's review/commit approval. Phase 4 has not started.

## Phase 16: local discovery and traveller experiences
- Added `travel_experiences` (migration 0003), `/experiences` (post, list by city, mine, delete own) and `/research/local`
  (four web topics with source links, labelled not verified). Author shown by display name only, never an e-mail.
- Frontend: Community page and an Explore "Local tips from the web" section; all text rendered as plain text.
- Verified: backend 793 passed, frontend 96 passed, ruff clean, backend mypy clean. A test caught a missing commit.
- NOT RUN: live Tavily/DuckDuckGo calls (hosts blocked in the sandbox).

## Phase 17: researched budget, web-grounded assistant, Explore pictures
- `services/costs.py`: food, local transport and attraction prices parsed from web snippets (Tavily/DuckDuckGo), converted
  with the ECB rates converter, outliers dropped by plausible bounds, median taken. Under 3 figures = no estimate, so the
  budget keeps its labelled PLACEHOLDER allowance. Lines carry `sources` links and provenance `estimated`.
- Assistant: prompt `trip_chat.v2` adds fresh web results (untrusted block, source domain cited). Plan summary now includes
  live flight/hotel prices and estimated budget lines. Web failure falls back to plan-only answers.
- Explore: `/research/images` uses Wikipedia's public summary API (no key). Person pages are skipped, image host is pinned
  to upload.wikimedia.org, every picture links to its page for author and licence.
- Verified: backend 801 passed, frontend 96 passed, ruff and mypy clean.
- NOT RUN (sandbox blocks the hosts or has no keys): live SerpApi, Tavily, DuckDuckGo, Wikipedia and OpenAI calls;
  Docker builds; CI; TLS; running the suite on Windows. Cost figures from real web pages are untested against real text.

## Phase 18: places that do not depend on a free server
- Overpass timed out in the worker (HTTP wait 10 s, server query up to 25 s): fixed (35 s, no per-server retry).
- New `DISCOVERY_PROVIDER=auto` (default): real places, ratings and coordinates from Google Maps through SerpApi, one
  cached search per category; OpenStreetMap is the fallback when the key is missing, the quota is gone or the search fails.
- Itinerary prompt v2 carries the pairwise travel-minutes table the validator enforces; failures list the unmet rules.
- Map and day-by-day list now appear in the planning result, under the itinerary and on the Map page.
- Verified: backend 806 passed, frontend 96 passed, ruff/mypy clean. NOT RUN: live SerpApi Maps, Overpass, OpenAI
  itinerary with the v2 prompt, Docker build.

## Phase 19 - 3D landing UI, live-only labels, country airports, LLM root-cause logging
- Frontend: layered CSS hero (original SVG art as CSS data URIs), glass header, theme-aware form fields (light/dark),
  badges reduced to Live / Live · saved / Estimate / AI notes / Sample, provider attribution moved to a quiet sources block.
- Flights: countries (France, Italy, ...) resolve to the main gateway airport; unknown places still fail clearly.
- LLM gateway: `llm_call_failed` now carries `root_cause` (innermost exception type + short message).
- Observed on the user's Docker: OpenAIConnectionError bursts in earlier runs; a direct POST from the worker later returned 200 in 1.5s (intermittent network).
- NOT RUN: Docker build of this version, Windows, other pages' visual check in both themes, mobile width, live France plan after the airport fix.

## Phase 20 - one-step planning (origin + destination only)
- Flights: any city name resolves to the nearest airports (offline `airportsdata` table + the existing geocoder, within 250 km);
  up to 3 airport pairs are tried until one returns fares. The airport code is shown on each result.
- Landing form and wizard step 1 now offer "Plan trip" / "Plan my whole trip": trip is saved with defaults
  (2 adults, INR, no budget) and planning starts at once; hotels, itinerary and map come from the planner.
- Checks are never bypassed: the critic still decides the verdict. With no budget set, the budget check is informational.
- NOT RUN: live flow on Docker/Windows, live SerpApi for a nearest-airport city, mobile width, other pages in dark mode.

## Phase 21 - India-only product, editorial home, chat that plans trips
- `services/india.py`: offline Indian/foreign place lists plus the geocoder's country code; foreign origin/destination is
  refused with "I plan trips in India only." and Indian places with a similar feel (Paris -> Pondicherry, Switzerland ->
  Kashmir/Manali, Maldives -> Andaman/Lakshadweep). Enforced in `POST /trips`; public `GET /india/check` for the landing page.
  Existing tests moved from Lisbon/Kyoto to Jaipur/Goa.
- Home page: image-led "Trip ideas across India" cards (12 destinations, original text), category filter, destination story
  page, Build-a-trip buttons. Pictures: Wikipedia first, DuckDuckGo image search as fallback; each shows its credit and source link.
  Layout follows the structure of an editorial tourism site; no text, images or branding were copied.
- `POST /assistant`: "plan a trip kanpur to Goa for 4 days" (English/Hinglish) creates the trip (2 adults, INR, no budget,
  ~30 days ahead) and queues planning; other India questions go to the LLM with web results; foreign places are refused.
- Header: key pages plus a "More" menu; category pills and form fields follow light/dark.
- NOT RUN: DuckDuckGo/Wikipedia image calls live, the assistant with a real OpenAI model, Docker build (the user's Docker has
  no outbound network at the moment), Windows, mobile width, itinerary/budget/explore pages in dark mode.

## Phase 22 - readable review notes, colour system, simpler chat box
- Review notes: internal place ids (gm-ChIJ...) are replaced by place names; every check has a plain "what it means / what to do"
  line (travel time, zig-zag route, far-apart places, no budget, no sources); generic info notes no longer repeat themselves.
- UI: sky-blue / blue / green palette, gradient header bar, coloured category chips and theme tiles, photo-first cards using `<img>`
  (reliable for Read more and the planning page), stats band, India-focused copy.
- Chat input is one rounded pill; messages up to 4000 characters (frontend, assistant, trip chat).
- Layout follows the structure of public trip-idea sites in general; MakeMyTrip's page could not be fetched (robots.txt), so it
  was not inspected and nothing was copied.
- NOT RUN: real photos from Wikipedia/DuckDuckGo, signed-in pages' header in a browser, mobile width, Docker build.

## Phase 23 - icon-tab header
- Header is now a slim gradient brand bar plus a strip of icon-over-label tabs (own line icons as CSS-mask data URIs, no
  third-party artwork), with hover hop, press feedback, active-tab underline and page fade-in; less-used pages sit under More.
- NOT RUN: signed-in header in a real session, mobile width.

## Phase 24 - bug fix: "Goa" resolved to Genoa; readable review and budget; fast photos; travel backdrop
- BUG (found from a user screenshot: Delhi to Goa flight at 2,019 USD): a 3-letter place name was treated as an IATA code,
  so "Goa" searched GOA (Genoa, Italy) and "Leh" searched LEH (Le Havre). Place names in the table now win over codes.
- Review notes: separate title / detail / "What to do" lines; "Approved, with a few tips" when only tips remain.
- Budget: summary card (total, travellers, days, budget meter), one row per cost with a plain name, icon, Live/Estimate chip;
  default currency is now INR; "How to read this page" box.
- Photos: downloaded on the Streamlit server in background threads (public https hosts only, redirects checked), cached a day,
  prefetched when a trip is created, shown with a shimmer placeholder then a fade-in; no broken-image icons. Wikipedia
  thumbnails requested at 960px with the small one as fallback.
- Dashboard: inline plan form, photo idea cards, travel tips; every page has a mountains/hills/sea backdrop.
- NOT RUN: real Wikipedia/DuckDuckGo downloads, a real SerpApi call after the airport fix, Docker, Windows, mobile width.

## Phase 25 - white panels removed, active tab, plain flight facts, no sample entry points
- Light theme: cards, forms, bordered boxes, expanders, chat messages, fields and the assistant typing bar use a sky-blue/green
  tint or are see-through; labels, tabs and buttons are bold; normal buttons are tinted pills (primary stays green to blue).
- Header: the open section is a filled green-blue pill (the tab key is `tabon_<n>` for the current page, `tab_<n>` otherwise).
- Dashboard: the "New trip" form no longer overlaps its heading; "Plan with chat" is one button, "Plan your trip".
- Wizard steps have no numbers. Photos fill a fixed frame (cover, centred) in the hero and in st.image.
- Real only: removed every "sample trip" button/notice from the pages (landing, dashboard, plan pages, gate, chat, explorer,
  workspace). The bundled sample plan remains only as a test fixture (tm_preview session key, not reachable from the UI).
  Landing stats are counted from the real destination list. Booking/payment stays a demo, labelled as such.
- Flights: FlightReport now records trip_type, travellers, depart_date, return_date (None for older plans). The page shows
  route + "Round trip"/"One way" + "N travellers" + dates, and each price carries "round trip · N travellers".
  The flight search is a round trip whenever the trip has an end date; children are not passed to the provider yet.
  NOT CONFIRMED: whether the provider's price is per person or for all travellers (flight_price_probe.py output still needed),
  so the page says "as quoted by the flight provider" instead of claiming one.
- NOT RUN: the signed-in dashboard/saved-trips/itinerary/budget pages in a real session, mobile width, Docker, a live flight call.

## Phase 26 - follow-up fixes from screenshots
- Landing: the search bar sits below the hero (no overlap) and its inner form has no second border.
- Budget pie: light sky-blue slices on a transparent background; title and legend follow the theme.
- Dashboard: each upcoming trip is one clickable card (the card is the button); the separate "Open ..." buttons are gone.
- NOT RUN: a real signed-in dashboard with real trips (checked with a harness that draws the same card buttons).

## Phase 27 - flight cabin class
- Choose Economy / Premium economy / Business / First: "Flight class" in the New trip wizard (Preferences step, saved as
  trip.preferences.travel_class) or in chat ("plan a trip from Kanpur to Goa in business class"). Default is Economy.
- The class goes to SerpApi google_flights as `travel_class` 1-4 and is part of the cache key. Each flight shows the cabin Google
  reported (None when it did not say, then nothing is shown). The summary card shows the class that was searched.
- The coordinator reads the cabin from our own "Cabin class: ..." line or from plain words; "business trip" is not a cabin.
- NOT RUN: a real SerpApi call with travel_class (parameter name and values follow SerpApi's documented google_flights API).
- Not done: a cabin picker on the short home/dashboard form (use the wizard or chat); changing the cabin of an already-planned trip.

## Phase 28 - PDF export of a trip
- `frontend/services/pdf.py` (fpdf2, built-in fonts, no font files) builds the PDF from the same plan JSON the pages use:
  route, dates, travellers, flights (cabin, round trip/one way, price with Live/Estimate wording), hotel, day-by-day with notes,
  budget lines and total, "Good to know" tips, sources. Missing sections are left out; nothing is invented.
- "PDF" on Saved trips and on the Planning page builds it on click, then shows "Download PDF". The cached PDF is dropped on "Plan again".
- Limits: text is reduced to Latin-1 (Rs for the rupee sign; non-Latin text becomes ?). No map image in the PDF.
- NOT RUN: the buttons in a real signed-in session; the PDF was rendered to an image from the bundled sample plan and read.

## Phase 29 - rupees only
- India-only product, so every amount is INR: the wizard has no currency picker ("Total budget in rupees"), trips and the
  Coordinator default to INR, and a different currency in a chat request is ignored with a visible assumption.
- Not done: converting an amount typed in another currency (it is read as rupees).

## Phase 30 - currencies, one way / round trip, passengers, PDF feedback, Explore photos, guide
- Currency: INR stays the default. The currency can be INR, NPR, BDT, LKR, BTN, PKR or MVR (quick forms, wizard, chat is INR).
  Frankfurter (ECB) has none of the neighbours, so a second real source, open.er-api.com (ExchangeRateApiConverter), is tried
  after it (FallbackConverter); a failure is "not converted", never a guess. NOT RUN live (no internet here): unit-tested with fixtures.
- Flights: Round trip or One way, from the quick forms, the wizard and chat ("one way"). TravelRequest.trip_type; one way sends no
  return date to the provider. Class and trip type, travellers and currency are shown above the quick form.
- Budget: a "Budget for N travellers" badge, "about X per person", and the plan's `travelers` is now read correctly (the page used
  keys that did not exist, so it always said 1 traveller). PDF budget heading says the same.
- PDF: "Making your PDF" spinner, "PDF is ready", a Download button, then a toast and "Downloaded: <file>" after the click.
  The browser decides where the file goes; the app can only say the download started.
- Explore: every attraction, hidden gem, best-season and cultural note has its own photo found from its text + destination
  (Wikipedia, then image search), downloaded in the background; no photo = no image. NOT RUN: real photo downloads.
- New "How to plan" page: 4 ways to start (quick form, chat, custom trip, ideas), what happens after Plan, what each choice means.

- Follow-up: the PDF button is now one small button (PDF -> Download -> Downloaded) with a toast; the earlier success boxes broke into vertical text in the narrow Saved trips column.

## Phase 31 - Explore relevance, airports, radios, header tagline
- Explore pictures accepted only when their source text contains every word of the destination (`about()`); DuckDuckGo results filtered the same way; no photo is better than an unrelated one. Each note now has a "Read more" DuckDuckGo search link; unrelated sections removed.
- Flights show take-off and landing airport names/codes (SerpApi `departure_airport`/`arrival_airport`); older saved plans need a fresh plan to show them. Only display, no airport picker.
- Flights radio (round trip / one way) restyled as clear filled circles; header shows "Plan your trip in India".
- Verified: backend 870 passed, frontend 115 passed, ruff clean, screenshots of new-trip preferences + header.
- NOT RUN: real photo relevance with live DuckDuckGo/Wikipedia; live SerpApi airport fields; mobile width.

## Phase 32 - Animated UI
- CSS-only motion pass in `skin3d.css`: sections slide in one after another, cards and photos lift/zoom on hover, buttons lift and press, primary buttons glow, header colour drifts slowly and the logo bobs, tabs react, radio circles pop when chosen.
- All of it is switched off under `prefers-reduced-motion`.
- Verified: frontend 115 passed, ruff clean, screenshot of the landing page after the animation settles. NOT RUN: other pages, mobile, a slow device.

## Phase 32 - Motion, Terms & Privacy, test-mode payments
- Frontend: `static/css/motion.css` (card lift, button press, tab indicator, input glow, radio pop, toasts, staggered
  page entrance; transform/opacity only, all inside prefers-reduced-motion: no-preference, 7 KB). Landing art and the
  existing page fade were left as they were. New page `pages/legal.py` (Terms, Privacy, Payments and refunds, plain
  language, placeholders for owner/contact/law), linked from the footer and the sign-in page. `pages/payment_done.py`.
- Payments: Razorpay Payment Links in TEST mode only (`backend/app/services/payments/razorpay.py`, `routes/payments.py`,
  table `payments`, migration 0004). Status comes from asking Razorpay (button) or its HMAC-signed webhook, never from the
  browser. `rzp_live_` keys fail config validation on purpose: TravelMate delivers no booking, so it must not take real money.
- Checkout "Real payment" tab renamed "Test payment" (it is not real).
- Verified: backend 882 passed, frontend 121 passed, ruff and mypy clean, screenshots of Terms & Privacy (light/dark, 1280/390).
- NOT RUN: any call to Razorpay (no network or keys in the sandbox: provider code is tested with fakes), the real
  webhook, Docker build, motion on real devices, a11y audit tool.

## Phase 33 - Account lockout, CI audit, Hindi switch, Trains link, Indian-style skin
- Backend: failed logins lock the account 15 min, then 1 h, 4 h, 16 h, capped at 24 h (level kept in Redis for 2 days,
  cleared by a good login or a password reset). No migration. Sign-in page tells people how long a lock lasts (same text
  for every email, so it does not reveal which accounts exist).
- CI audit: `filelock` 4.4.2 and `litellm` 1.108.29 (older litellm required filelock<4).
- Frontend: Hindi / English switch in the header (`utils/i18n.py`, `utils/hindi.py`). English is the default and a reload
  starts in English. Translated: header, navigation, footer, home page, sign-in, shared notices, Trains tab. Everything
  else (other pages, legal text, AI-written plan text, place names) stays English on purpose.
- Trains: third tab on Flights and hotels. No timetable, fare or seat data is shown (no free official feed); it names the
  route and links to IRCTC (`https://www.irctc.co.in/nget/train-search`, opens in a new tab). TravelMate does not book trains.
- Look: `static/css/indian.css` (indigo header with a jaali lattice and a marigold toran edge, saffron actions, lattice over
  the home hero). Additive only. Photos still come from Wikipedia and web image search as before.
- Verified: frontend 131 passed, ruff clean, real-browser check of the English/Hindi switch both ways and screenshots of
  the home page. NOT RUN: GitHub CI, e2e flows, mobile width, dark mode look, the IRCTC link itself (no network to
  irctc.co.in), the Trains tab in a real browser.

## Phase 34 — India theme for the whole app, light and dark, with a switch back (UI_THEME)

- One palette (variables in `frontend/static/css/india.css`) for every page, signed out and signed in; light and dark follow the system setting.
- Header: visitors get Plan a trip / Trains / How to plan / Terms + language + Sign in; signed-in users get Home / Plan with chat / New trip / Trains / Saved trips + More + language + profile.
- Landing: concept-style search card with mode pills (Whole trip, Flights, Stays, Trains, Places) and "Try" chips. Trains has its own panel and page that open IRCTC (no train data of our own).
- Fonts Poppins and Yatra One (SIL OFL) ship with the app; Streamlit theme primaryColor is saffron.
- `UI_THEME=classic` brings the previous look back; tests run in both modes (138 passed each).
- Checked in a real browser (Playwright, throw-away Postgres/Redis, sample plan data): light and dark on landing, sign-in, trains, dashboard, new trip, saved trips, itinerary, budget, flights/hotels, explore, book, map, assistant; mobile 390px on landing and dashboard.
- Not run: GitHub CI, e2e flows, dark-mode check of every page (workspace, profile, admin, community), tablet width, real photos (sandbox has no internet), real IRCTC click.

## Phase 35 - Two themes (same features), live clock, how-to video, calmer buttons
- Theme picker in the header: Indian (default) and Sky blue (the original). Pastel was tried and removed. The choice only changes colours and fonts: layout and features are the same in both (the Phase 34 visitor/member headers and landing extras were removed). `?theme=` keeps the choice on reload; `UI_THEME=india|sky` sets the default (`classic` = sky).
- Header: the "Plan trips across India" line is gone for visitors; the home page mode pills (Whole trip, Flights, Stays, Trains, Places) are kept in both themes and the Trains pill opens a direct IRCTC button (Flights & hotels also has a Trains tab). Indian primary buttons use a lighter orange.
- Hindi switch removed (English only). `utils/hindi.py` and its tests are gone.
- Trains is no longer a page: it is a tab on Flights & hotels with a direct IRCTC button.
- Date and time (hours and minutes, no seconds) above the header, from the visitor's own device.
- How to plan page: `static/video/how-to-plan.mp4` (a real Playwright recording of the UI, English captions) autoplays, muted and looping.
- Sample prices are never shown ("Live price not available"); the Demo row was removed from the landing page. Real data needs the provider keys on the server.
- Buttons are flatter in every theme (`polish.css`); active tab is a soft tint with an underline; the header gradient no longer animates (it showed a hard seam).
- Phones: header wraps (theme picker visible); sun/cloud/plane decoration no longer covers the headline.
- Checks run: ruff clean; frontend pytest in both themes (135 passed each); overlap/overflow script at 1280, 1024, 768, 390 and 320 px on landing, sign-in, dashboard, new trip, chat, saved trips, how to plan (Indian light, Pastel dark).
- NOT RUN: CI, e2e flows, real photos (no internet in the sandbox), real IRCTC click, dark mode of every page, Sky theme at every width.
- Fix: destination page crashed in Highlights (a variable named `pictures` hid the pictures module, and `card_photos` returns a tuple). Highlight photos now load in the background like the home cards; regression test added.
- Trip idea cards keep the same height in a row so the Read more / Build a trip buttons line up.

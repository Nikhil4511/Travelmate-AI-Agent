# REQUIREMENTS_CHECKLIST  (legend: [x] done and tested, [~] partial, [ ] not started, [!] blocked)

## Foundation (Phase 2)
- [x] Python 3.12 venvs, pinned dependency locks, compatibility check of ADK + LiteLLM + LangGraph + LangChain
- [x] Config with fail-fast validation, secrets never printed
- [x] Structured logging with redaction
- [x] Typed exception hierarchy and stable JSON error envelope
- [x] FastAPI factory, request-id, security headers, strict CORS, docs off in production
- [x] /health and /health/ready against real PostgreSQL and Redis
- [x] ARQ worker skeleton running through real Redis
- [x] Streamlit shell with CSS tokens and backend status panel
- [~] Docker Compose / Dockerfiles written, [!] NOT run (no Docker daemon here)
- [ ] CI workflow (`.github/workflows/` is empty; Phase 14)

- [x] Google ADK + LiteLLM verified offline against OpenAI wire format (function tools); [!] real-OpenAI check needs your key
- [x] Provider-independent adapters + labelled DEMO flight/hotel providers (no live data claimed)
- [x] ADK fallback service: folder plan + adapter Protocol only (not built, by decision)
- [x] Windows/PowerShell dev guide, LF line-ending policy, BFF session-auth ADR

- [!] PENDING owner verification, NOT PASSED: real-OpenAI check (`scripts/live_openai_check.py`) and `docker compose up`

## Phase 3: Authentication and Database
- [x] 19 models + Alembic migration (tested up/down/drift on real PostgreSQL)
- [x] Registration, login, logout, password change/reset, Argon2id, server-side sessions, lockout, rate limits
- [x] Ownership-scoped trips CRUD (identical 404), RBAC (admin only via script), body-size limit
- [x] Security test suite (IDOR, route-walk auth coverage, token tampering, injection, CORS). 191 backend tests passed
- [~] Migrations in Docker/compose written, [!] NOT run (no Docker daemon)
- [!] Password-reset email delivery: no provider yet (log-only in development)

## Phase 4: OpenAI and LangChain
- [x] Gateway: tiers, retries, deadline, token budget, typed errors (fake model + local wire server)
- [x] Prompt templates (versioned, injection-hardened), structured outputs with one repair, tool loop + demo-labelled travel tools
- [x] Real-OpenAI acceptance of our strict schemas/tools: PASSED, run by the owner on 2026-11-10 (4/4 checks)

## Phase 5: Individual Agents
- [x] Ten agents built and tested one at a time (378 backend tests); chained run of all ten passes offline
- [x] No invented prices/ratings/links (providers only), no LLM arithmetic (Decimal), prompt-injection hardening, itinerary rules
- [!] Real-model run of Coordinator/Destination/Itinerary: NOT RUN (`scripts/live_openai_check.py` check 5, needs your key)
- [ ] Real weather/places/currency/flight/hotel providers (agents currently use labelled DEMO data)

## Phase 6: LangGraph
- [x] Typed state, supervisor, parallel research, conditional routing, capped Critic revision loop
- [x] Retries/backoff, timeouts, failure isolation, HITL interrupt/resume, PostgreSQL checkpointing + run/agent logs (real PostgreSQL tests)
- [x] Real-model end-to-end run: PASSED on user's machine (checks 5-6), happy path only
- [x] HTTP endpoint / worker / frontend trigger (Phase 11; verified with a fake model server, real-model run NOT RUN)

## Phase 7: ADK
- [x] ADK specialist behind adapter Protocol, optional (`ADK_ENABLED`), no silent fallback, offline contract tests
- [!] Live check 7 against real model: NOT RUN
- [ ] `ADK_MODE=service` (intentionally not built: not needed)

## Phase 8: Real providers
- [x] Open-Meteo weather (forecast + labelled climate averages), OpenStreetMap places, geocoding chain; timeouts, retries, cache, stale-if-error
- [x] Flights/hotels remain demo, modular registry; demo prices never shown as prices (`price_display`, tested)
- [x] Provider docs (`docs/PROVIDERS.md`) and tests with local fixtures
- [!] Live check against the real services: NOT RUN (`scripts/live_provider_check.py`)
- [x] UI badges and OSM/Open-Meteo attribution on screen (Phase 10; shown on sample plan)

## Phase 9: Budget, geography, critic quality
- [x] Real currency conversion (Frankfurter) with cache/stale/never-guess; budget states rate and source
- [x] Route geography metrics + ZIGZAG / HEAVY / TOO_LONG rules wired into the Critic and revision loop
- [x] Programmatic evals: 18 labelled Critic scenarios (precision = recall = 1.00), revision convergence and cap
- [!] Live currency check: NOT RUN (`scripts/live_provider_check.py`)
- [ ] Destination-specific cost data (allowances are placeholders); routing provider (needs key)

## Phases 10 to 14
- [ ] (LLM gateway done in Phase 4; individual agents done in Phase 5)
- [x] Premium frontend (14 pages) - Phase 10; real-trip plan pages wait for the Phase 11 API (sample plan only)
- [x] Integration  - [x] LangSmith (live check NOT RUN)  - [x] Security audit (self-audit, see docs/SECURITY_AUDIT.md)  - [x] Deployment (compose/Caddy/CI written; Docker build + CI run + real TLS NOT RUN)

## Phases 15 to 17 (resume-readiness)
- [x] SerpApi flights/hotels adapters (mock-payload tested; live check NOT RUN)  - [x] Web research layer (Tavily + DuckDuckGo)
- [x] Plain-language review verdict  - [x] Map falls back to discovered places  - [x] Community experiences + local tips
- [x] Researched budget with source links  - [x] Web-grounded assistant  - [x] Explore pictures (Wikipedia)
- [ ] Payment stays demo by decision. Live provider/OpenAI/Tavily calls NOT RUN.

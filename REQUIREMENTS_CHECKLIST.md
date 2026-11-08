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

## Phases 3 to 14
- [ ] Auth, DB models/migrations, RBAC, ownership  - [ ] LLM gateway  - [ ] 10 agents  - [ ] LangGraph
- [ ] ADK adapter  - [ ] Real providers  - [ ] Travel intelligence  - [ ] Premium frontend (14 pages)
- [ ] Integration  - [ ] LangSmith  - [ ] Security audit  - [ ] Deployment

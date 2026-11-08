# adk_service (PLANNED, NOT IMPLEMENTED)

Fallback only. It is built **only if** Google ADK cannot run reliably inside the main backend
environment. As of Phase 2 it can: `backend/tests/integration/test_adk_litellm.py` passes, so
`ADK_MODE=in_process` is the default and this folder stays a plan.

LangGraph remains the only orchestrator. The service would host the two ADK specialists
(Destination Research, Local Discovery) behind HTTP, and the backend would call it through the
same `SpecialistAgent` Protocol defined in `backend/app/agents/adapters/base.py`, so no workflow code changes.

## Planned contract (not yet built)
- `POST /v1/specialists/{name}/run`  body = `SpecialistInput`, response = `SpecialistOutput`
- `GET  /health`
- Auth: shared bearer secret (`ADK_SERVICE_TOKEN`), service reachable only on the Compose network (no published port)
- Own `requirements.txt` and non-root Dockerfile; no database access; OpenAI key via environment only
- Tool allow-list per specialist; external text treated as untrusted data

## Trigger to build it
Any of: unresolvable dependency conflict with the main stack, ADK instability against the real OpenAI endpoint
(see `scripts/live_openai_check.py`), or a need to scale specialists independently.

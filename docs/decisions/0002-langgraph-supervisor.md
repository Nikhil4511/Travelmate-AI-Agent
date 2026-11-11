# ADR 0002: LangGraph supervisor workflow

Status: accepted (Phase 6). Not yet verified against the real model.

## Decision
- LangGraph is the primary orchestrator. ADK stays optional/planned.
- The supervisor is a pure function (`decide(state)`), not an LLM: routing is deterministic, testable and costs no tokens.
- Research agents run in parallel; failures are isolated and mark the plan `degraded` (never `complete`).
- Critic revisions are capped (`MAX_REVISIONS`, default 2). `OVER_BUDGET` is reported, never looped.
- Human-in-the-loop uses `interrupt()`/`Command(resume=...)`; clarification rounds capped at 3.
- State holds JSON-compatible dicts only so any process can resume a checkpoint.
- Checkpoints use `AsyncPostgresSaver` (LangGraph owns its tables via `setup()`, outside Alembic).
  `planning_runs` / `agent_execution_logs` are our own audit tables, written resume-safely.

## Consequences
- psycopg async needs the selector event loop on Windows outside Docker.
- Plans live in the checkpoint until the API integration phase persists them to `itineraries`.
- Conversation memory is not implemented yet.

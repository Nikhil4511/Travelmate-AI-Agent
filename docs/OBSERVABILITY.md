# Observability (LangSmith)

Tracing is **off by default** (`LANGSMITH_TRACING=false`). Turn it on with a key in `.env`:

```
LANGSMITH_TRACING=true
LANGSMITH_API_KEY=...        # never commit it
LANGSMITH_PROJECT=TravelMate-AI
```

Both the API and the worker read these settings at startup, so restart both after changing them.

## What a trace contains
One trace tree per planning run (`planning_run`, resumed runs are marked `resumed=true`) and per chat message (`trip_chat`).
Inside: the LangGraph nodes, every LLM call (prompt tag such as `itinerary_plan@v1`, node name, token counts, latency, errors).
Metadata is only random ids (run id, trip id), app version and environment. **No e-mail address, user id or token is added.**

## Privacy (default: redaction ON)
With `TRACE_REDACTION_ENABLED=true` every free-text value (traveller text, prompts, model answers) is replaced by
`[hidden:<length>]` before it leaves the process. You still see structure, token usage, timing and failures, which is what is
needed to debug cost and latency. Secrets (API keys, bearer/JWT tokens), e-mail addresses and long digit runs are masked
**even when redaction is turned off**. Production refuses to start with redaction off.
To debug prompt quality locally you may set `TRACE_REDACTION_ENABLED=false` (outside production) and use only test trips.

## Safety properties (tested)
- Disabled means disabled: stray `LANGSMITH_*` / `LANGCHAIN_*` environment variables cannot enable it.
- A LangSmith outage, bad key or slow network never fails or slows a planning run (sending is in a background thread,
  shutdown flush is limited to 5 s).
- `LANGSMITH_SAMPLE_RATE` lowers volume and cost (0.0 sends nothing).

## Verification status
Tested here with a local capture server that speaks LangSmith's ingest paths (`tests/integration/test_tracing.py`):
payload contents, auth header, sampling, redaction, outage. **Not proven:** that the LangSmith cloud accepts and shows
the traces. Run `python scripts\live_langsmith_check.py` with your key for that.

## Using the data
Filter by tag `travelmate` and by metadata `travelmate_run_id` (the `planning_runs.id` shown by the API). The offline quality
suites in `backend/tests/evals` do not need LangSmith.

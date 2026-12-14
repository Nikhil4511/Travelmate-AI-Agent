# Security audit (Phase 13)

Scope: the code as of Phase 12 (API, worker, queue, LangGraph agents, chat, tracing, Streamlit frontend, Docker files).
Method: automated scanners, a route-by-route authorization sweep, targeted attack tests, and a manual review of every place
untrusted text (users, the model, data providers) reaches a sink. This is a self-audit by the builder, not an independent
penetration test.

## Findings and fixes
| # | Finding | Severity | Fix | Proof |
|---|---------|----------|-----|-------|
| 1 | Plan text from the model or providers (questions, warnings, next steps, weather condition, notes, attribution) was rendered as Markdown. `![](https://attacker/x.png)` would make the browser fetch an attacker-chosen URL (tracking beacon) and links could be injected | Medium | All sinks use `md_escape`; template output is rendered with `st.html` (no Markdown parsing, DOMPurify) instead of `st.markdown(unsafe_allow_html=True)`; removed a double-escaping bug | `frontend/tests/test_hostile_plan.py` (6 payloads x 6 pages). Mutation check: removing one escape fails 6 tests |
| 2 | A NUL byte in any text field (trip title, destination, preferences, chat...) crashed the INSERT with an unhandled PostgreSQL error (500) | Medium | `StrictRequest` base for every request model rejects control characters and bidi overrides (422, input not echoed) and over-deep JSON | `test_control_characters_are_refused_everywhere_text_is_accepted` |
| 3 | Trip text was copied into the model request verbatim (newlines could forge fake instruction lines) | Low | Free text collapsed to one short printable line; still wrapped as untrusted data by the Coordinator | `test_hostile_trip_text_cannot_add_lines_to_the_model_request` |
| 4 | Chat had a per-minute limit but no daily cap: LLM cost abuse by a signed-in user | Medium | `USER_DAILY_CHAT_LIMIT` (default 100) | `test_daily_chat_cap_stops_cost_abuse` |
| 5 | A queued planning job still ran if the trip was deleted or the account disabled while it waited | Low | Worker checks trip existence and `users.is_active`, fails the run without calling the model | `test_job_for_a_deleted_trip_or_disabled_account_never_calls_the_model` |
| 6 | `scripts/live_langsmith_check.py` env loader kept inline `# comments` in values | Low (tooling) | Fixed | manual |

## Checked and found sound (existing tests, still passing)
Every documented route requires a session unless on an explicit allow-list (and the list has no stale entries); other users' trips
and runs look exactly like missing ones (no existence oracle); runs, plan and chat are owner-scoped; admin is enforced on the
backend; roles cannot be self-assigned; tokens are random, hashed at rest, revoked on logout / password change / disable;
no session fixation; login failures are indistinguishable and burn constant time; lockout and per-IP/per-account rate limits;
`X-Forwarded-For` ignored unless trusted; SQL-injection strings stored inertly; error bodies never contain tracebacks;
body-size and JSON-depth limits; security headers and CORS; secrets/Bearer tokens redacted from logs and LangSmith traces;
HTTP clients do not follow redirects; containers run as non-root, Postgres/Redis are not published, Redis needs a password.

## Scanners
- bandit (medium and above): clean after removing literal bidi characters from a source file.
- pip-audit: frontend clean. Backend: one package, see accepted risk.
- Secret scan of tracked files and git history: no keys found.

## Accepted / residual risks
- **filelock 3.32.7** (13 advisories, fixed only in 4.x). `litellm 1.108.2` requires `filelock<4`, so upgrading breaks the
  dependency set. The advisories concern SQLite read/write lock races and soft-lock markers; this app never uses those lock
  types (filelock is used only by model-cost/tokenizer caches inside the container). Re-check when litellm allows 4.x.
- Streamlit cannot set a custom Content-Security-Policy; the app depends on its XSRF protection, `st.html` sanitising and
  escaping. Put a reverse proxy with CSP in front in production (Phase 14).
- Sessions live in Streamlit server memory (BFF): a frontend restart signs everyone out, and there is no per-session cap.
- Demo providers and the chat model are not authorities: chat output is shown as plain text and prompts treat the plan as data,
  but a model can still say wrong things; the UI labels AI notes as unverified.
- No account e-mail verification and no 2FA. No audit log table for admin actions.
- The LLM provider and LangSmith receive trip data (LangSmith: structure only by default).
- Not done: independent penetration test, fuzzing, load/DoS testing beyond request-size and rate limits, Docker image scan
  (no Docker in the sandbox), TLS (terminate at the proxy).

## orjson 3.13.0: accepted risk (PYSEC-2026-4403, 4404, 4405, 4406)
pip-audit lists no fixed version and 3.13.0 is the newest release. Ignored in CI until a fixed orjson is published; re-run pip-audit without the ignores when upgrading.

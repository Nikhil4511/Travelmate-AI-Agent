# Development on Windows 11 (PowerShell + Docker Desktop + VS Code)

All commands are PowerShell. Replace `\` with `/` only inside Linux containers.
Status key: **[tested]** = I ran the Linux equivalent in the build sandbox; **[not run]** = written but I could not
execute it there (no Docker daemon, no Windows). If one of those fails for you, send me the exact error output.

## 0. One-time setup
1. Docker Desktop: Settings > General > "Use the WSL 2 based engine"; keep **Linux containers** selected.
2. Python 3.12 (for the VS Code venv and scripts): `py -3.12 --version`
3. Git line endings: the repo ships a `.gitattributes` forcing LF for Dockerfiles, YAML, Python and shell files, so
   containers never see CRLF. Do not override it. Check: `git config core.autocrlf` (any value is fine with `.gitattributes`).
4. Never copy a `.venv*` folder between machines. Create your own (section 3).

## 1. Create your .env (secrets are generated for you)  [tested]
```powershell
python scripts\generate_env.py
```
Expected: `Wrote ...\.env with generated secrets (permissions 0600).` (on Windows the permission note is cosmetic).
It refuses to overwrite an existing `.env` (add `--force` only if you mean it). Secrets are never printed.
`.env` is git-ignored. Leave `OPENAI_API_KEY` empty until you want live AI calls.

## 2. Run the whole stack in Docker  [not run: needs Docker daemon]
```powershell
docker compose config -q            # validates the file; no output + exit 0 = valid   [tested: valid]
docker compose up --build -d
docker compose ps                   # expect postgres, redis, worker, backend, frontend all "Up"/"healthy"
Invoke-RestMethod http://localhost:8000/health
Invoke-RestMethod http://localhost:8000/health/ready
Start-Process http://localhost:8501
```
Expected (this is what the same API returned in my live run):
```text
/health        -> status: ok, environment: development, version: 0.1.0
/health/ready  -> status: ready, components.database.ok = True, components.redis.ok = True
```
Useful: `docker compose logs -f backend` | `docker compose logs worker` | `docker compose down` |
`docker compose down -v` (also deletes the database and Redis volumes).
Only backend (8000) and frontend (8501) are published, bound to 127.0.0.1. PostgreSQL and Redis are not exposed.

## 3. Python venv for VS Code (IntelliSense, running tests)  [commands not run on Windows]
```powershell
py -3.12 -m venv .venv-backend
.\.venv-backend\Scripts\Activate.ps1      # if blocked:  Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
python -m pip install -r backend\requirements.txt -r backend\requirements-dev.txt   # dev file = tools only; install both
cd backend
python -m pytest -q
```
VS Code: Ctrl+Shift+P > "Python: Select Interpreter" > `.venv-backend\Scripts\python.exe`.
Frontend: same steps with `.venv-frontend` and `frontend\requirements.txt`, then `cd frontend; python -m pytest -q`.

**Expected on Windows:** unit tests pass. The tests that start real PostgreSQL/Redis processes look for Linux
binaries and will **skip with "BLOCKED: ... not installed"**. That is intentional, not a silent pass. The full suite
(42 backend, 19 frontend as of today) ran green on Linux; CI on Linux will be the place that runs all of it.

## 4. Check OpenAI + Google ADK + LiteLLM with YOUR key  [BLOCKED in the sandbox: no key]
Put `OPENAI_API_KEY=...` and `OPENAI_MODEL_FAST=<a model your account can use>` in `.env`, then:
```powershell
python scripts\live_openai_check.py
```
Expected: six `OK` lines (structured output, tool call, ADK/LiteLLM, the LLM agents, and the whole LangGraph workflow) and `RESULT: all live checks passed`.
The last two lines start `OK  agents:` and `OK  workflow:` (these use DEMO places/weather; only the model is real).
Exit code `2` and `BLOCKED: ...` means the key/model is not set. The key is never printed.
Why this matters: the offline test (`backend\tests\integration\test_adk_litellm.py`) proves the ADK -> LiteLLM ->
OpenAI-protocol mechanics against a local fake server; only this script proves it against the real service.
If it fails with an ADK/LiteLLM error, that is the trigger to build `adk_service\` (see its README).

## 4b. Running the LangGraph workflow outside Docker on Windows
The PostgreSQL checkpointer uses psycopg async, which cannot run on Windows' default `ProactorEventLoop`.
Outside Docker, set the selector loop before starting the loop:
```python
import asyncio, sys
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
```
Containers are Linux, so Docker needs nothing. Not tested on Windows here.

## 5. Moving to a VPS later
The same `docker-compose.yml` is the deployment unit (Linux containers, env-driven config, no host paths).
Render/Railway would reuse the two Dockerfiles with managed Postgres/Redis; nothing here is Windows-specific.

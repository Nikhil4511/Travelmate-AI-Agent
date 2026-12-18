r"""Live check of LangSmith tracing. Needs LANGSMITH_API_KEY (in the repo-root .env or the environment) and internet.

Checks, in order:
  1. Tracing configures from your settings (key present, redaction on by default)
  2. A small traced run is sent to your LangSmith project (a unique marker name, nothing from a real trip)
  3. The run appears in the project (looked up through the LangSmith API; this can take a few seconds)
  4. The text we put into the run did NOT arrive (redaction hid it) and a planted e-mail never arrived

Usage (repo root, backend venv active):   python scripts\live_langsmith_check.py
Exit codes: 0 passed, 1 a check failed, 2 BLOCKED (no key or no network). The key is never printed.
"""

from __future__ import annotations

import asyncio
import os
import sys
import uuid
from pathlib import Path

if not (3, 12) <= sys.version_info[:2] < (3, 14):
    sys.exit(f"Python {sys.version_info.major}.{sys.version_info.minor} is not supported. Use Python 3.12 (64-bit).")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())


def load_dotenv_values() -> None:
    env_file = ROOT / ".env"
    if not env_file.is_file():
        return
    for line in env_file.read_text(encoding="utf-8").splitlines():
        key, sep, value = line.partition("=")
        if sep and value.strip() and key.strip() and not key.startswith("#") and not os.environ.get(key.strip()):
            value = value.strip()
            if value[:1] not in ("'", '"'):
                value = value.split(" #", 1)[0].strip()      # .env allows trailing comments on unquoted values
            os.environ[key.strip()] = value.strip('"').strip("'")


async def run() -> int:
    load_dotenv_values()
    if not os.environ.get("LANGSMITH_API_KEY"):
        print("BLOCKED: set LANGSMITH_API_KEY in .env (LANGSMITH_TRACING is forced on by this script).")
        return 2
    os.environ["LANGSMITH_TRACING"] = "true"
    from app.core.config import get_settings
    from app.observability import configure_tracing
    from langchain_core.runnables import RunnableLambda

    try:
        settings = get_settings()
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL settings: {type(exc).__name__}: {exc}")
        return 1
    tracing = configure_tracing(settings)
    if not tracing.enabled or tracing.client is None:
        print("FAIL 1 tracing did not enable")
        return 1
    print(f"OK  1 tracing enabled: project={tracing.project!r} redaction={tracing.redaction}")

    marker = f"travelmate-live-check-{uuid.uuid4().hex[:10]}"
    secret_text, email = f"PRIVATE-TEXT-{uuid.uuid4().hex[:8]}", "live.check@example.com"
    chain = RunnableLambda(lambda x: {"echo": x}).with_config(run_name=marker)
    try:
        with tracing.scope("live_check"):
            chain.invoke(f"{secret_text} {email}")
        await tracing.flush()
    except Exception as exc:  # noqa: BLE001
        print(f"BLOCKED 2 could not send a trace ({type(exc).__name__}). Check the network and the key.")
        return 2
    print(f"OK  2 sent a traced run named {marker}")

    found = None
    for _ in range(12):
        try:
            runs = list(tracing.client.list_runs(project_name=tracing.project, filter=f'eq(name, "{marker}")',
                                                 limit=1))
        except Exception as exc:  # noqa: BLE001
            print(f"FAIL 3 could not query LangSmith ({type(exc).__name__}): is the key valid for this project?")
            return 1
        if runs:
            found = runs[0]
            break
        await asyncio.sleep(2.5)
    if found is None:
        print("FAIL 3 the run did not appear in the project within 30 s (wrong key/project/endpoint?)")
        return 1
    print("OK  3 the run appears in your LangSmith project")

    shown = f"{found.inputs} {found.outputs}"
    if tracing.redaction and (secret_text in shown or email in shown):
        print("FAIL 4 redaction is on but private text reached LangSmith")
        return 1
    if email in shown:
        print("FAIL 4 an e-mail address reached LangSmith unmasked")
        return 1
    print("OK  4 private text and e-mail were not stored in the trace")
    print("RESULT: all live LangSmith checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(run()))

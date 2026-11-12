"""Start a REAL stack (PostgreSQL, Redis, FastAPI, Streamlit) and run the Playwright flows against it.

Run with the BACKEND venv:  python e2e/stack.py
Playwright runs with whichever python has it installed (E2E_PYTHON, default python3).
Nothing is mocked: no OpenAI key is needed because Phase 10 pages do not call the model.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from tests import db_utils  # noqa: E402
from tests.servers import free_port, postgres_server, redis_server, wait_for_port  # noqa: E402


def main() -> int:
    backend_py = ROOT / ".venv-backend" / "bin" / "python"
    frontend_py = ROOT / ".venv-frontend" / "bin" / "python"
    shots = ROOT / "e2e" / "screenshots"
    shots.mkdir(exist_ok=True)
    procs: list[subprocess.Popen[bytes]] = []
    try:
        with postgres_server() as pg, redis_server() as redis:
            url = db_utils.create_database(pg, prefix="e2e")
            db_utils.upgrade(url)
            api_port, ui_port = free_port(), free_port()
            env = {**os.environ, "ENVIRONMENT": "development", "DATABASE_URL": url, "REDIS_URL": redis,
                   "SECRET_KEY": "e2e-secret-key-" + "a" * 40, "JWT_SECRET_KEY": "e2e-jwt-key-" + "b" * 40,
                   "AUTH_RATE_LIMIT_PER_MINUTE": "1000", "CORS_ALLOWED_ORIGINS": f"http://127.0.0.1:{ui_port}"}
            procs.append(subprocess.Popen(
                [str(backend_py), "-m", "uvicorn", "app.main:create_app", "--factory", "--port", str(api_port)],
                cwd=ROOT / "backend", env=env))
            wait_for_port(api_port)
            fenv = {**os.environ, "API_BASE_URL": f"http://127.0.0.1:{api_port}"}
            procs.append(subprocess.Popen(
                [str(frontend_py), "-m", "streamlit", "run", "app.py", "--server.port", str(ui_port),
                 "--server.headless", "true", "--browser.gatherUsageStats", "false"],
                cwd=ROOT / "frontend", env=fenv))
            wait_for_port(ui_port)
            time.sleep(2)
            flows = subprocess.run(
                [os.environ.get("E2E_PYTHON", "python3"), str(ROOT / "e2e" / "flows.py")],
                env={**os.environ, "UI_URL": f"http://127.0.0.1:{ui_port}", "SHOTS": str(shots)}, check=False)
            return flows.returncode
    finally:
        for p in procs:
            p.terminate()
        for p in procs:
            try:
                p.wait(timeout=10)
            except subprocess.TimeoutExpired:
                p.kill()


if __name__ == "__main__":
    raise SystemExit(main())

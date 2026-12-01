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

from tests import db_utils
from tests.servers import free_port, postgres_server, redis_server, wait_for_port


def main() -> int:
    backend_py = ROOT / ".venv-backend" / "bin" / "python"
    frontend_py = ROOT / ".venv-frontend" / "bin" / "python"
    shots = ROOT / "e2e" / "screenshots"
    shots.mkdir(exist_ok=True)
    procs: list[subprocess.Popen[bytes]] = []

    def stop_all() -> None:
        for p in reversed(procs):
            p.terminate()
        for p in procs:
            try:
                p.wait(timeout=10)
            except subprocess.TimeoutExpired:
                p.kill()

    with postgres_server() as pg, redis_server() as redis:
        try:
                url = db_utils.create_database(pg, prefix="e2e")
                db_utils.upgrade(url)
                api_port, ui_port = free_port(), free_port()
                fake_port = free_port()
                procs.append(subprocess.Popen([str(backend_py), str(ROOT / "e2e" / "fake_openai.py"), str(fake_port)]))
                wait_for_port(fake_port)
                env = {**os.environ, "ENVIRONMENT": "development", "DATABASE_URL": url, "REDIS_URL": redis,
                       "SECRET_KEY": "e2e-secret-key-" + "a" * 40, "JWT_SECRET_KEY": "e2e-jwt-key-" + "b" * 40,
                       "AUTH_RATE_LIMIT_PER_MINUTE": "1000", "CORS_ALLOWED_ORIGINS": f"http://127.0.0.1:{ui_port}",
                       "LLM_ENABLED": "true", "OPENAI_API_KEY": "e2e-fake-key", "OPENAI_MODEL_FAST": "fake",
                       "OPENAI_MODEL_REASONING": "fake", "OPENAI_BASE_URL": f"http://127.0.0.1:{fake_port}/v1",
                       "WEATHER_PROVIDER": "demo", "DISCOVERY_PROVIDER": "demo", "CURRENCY_PROVIDER": "none"}
                procs.append(subprocess.Popen(
                    [str(backend_py), "-m", "uvicorn", "app.main:create_app", "--factory", "--port", str(api_port)],
                    cwd=ROOT / "backend", env=env))
                wait_for_port(api_port)
                procs.append(subprocess.Popen([str(backend_py), "-m", "arq", "app.workers.worker.WorkerSettings"],
                                              cwd=ROOT / "backend", env=env))
                fenv = {**os.environ, "API_BASE_URL": f"http://127.0.0.1:{api_port}"}
                procs.append(subprocess.Popen(
                    [str(frontend_py), "-m", "streamlit", "run", "app.py", "--server.port", str(ui_port),
                     "--server.headless", "true", "--browser.gatherUsageStats", "false"],
                    cwd=ROOT / "frontend", env=fenv))
                wait_for_port(ui_port)
                time.sleep(2)
                ui_url = f"http://127.0.0.1:{ui_port}"
                caddy_bin = os.environ.get("CADDY_BIN")
                if caddy_bin:      # PROXY mode: browse through the production Caddyfile (TLS, headers, CSP)
                    proxy_port = free_port()
                    cenv = {**os.environ, "DOMAIN": f"localhost:{proxy_port}", "UPSTREAM": f"127.0.0.1:{ui_port}",
                            "ACME_EMAIL": "ops@example.com"}
                    procs.append(subprocess.Popen(
                        [caddy_bin, "run", "--config", str(ROOT / "deploy" / "Caddyfile"), "--adapter", "caddyfile"],
                        env=cenv, cwd=ROOT / "e2e"))
                    wait_for_port(proxy_port)
                    time.sleep(2)
                    ui_url = f"https://localhost:{proxy_port}"
                flows = subprocess.run(
                    [os.environ.get("E2E_PYTHON", "python3"), os.environ.get("E2E_FLOWS", str(ROOT / "e2e" / "flows.py"))],
                    env={**os.environ, "UI_URL": ui_url, "SHOTS": str(shots), "CSP_CHECK": "1" if caddy_bin else ""}, check=False)
                return flows.returncode
        finally:
            stop_all()


if __name__ == "__main__":
    raise SystemExit(main())

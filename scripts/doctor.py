"""Diagnose a LOCAL (non-Docker) setup and say exactly what to fix.

Run from the project root with the BACKEND venv:   python scripts\\doctor.py
Never prints secret values.
"""

from __future__ import annotations

import asyncio
import socket
import sys
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
BAD: list[str] = []


def ok(msg: str) -> None:
    print(f"  OK    {msg}")


def bad(msg: str, fix: str) -> None:
    print(f"  FAIL  {msg}\n        -> {fix}")
    BAD.append(msg)


def read_env(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        v = v.split(" #")[0].strip().strip('"').strip("'")
        out[k.strip()] = v
    return out


def port_open(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=2):
            return True
    except OSError:
        return False


async def check_db(url: str) -> None:
    import asyncpg

    u = urlsplit(url.replace("postgresql+asyncpg", "postgresql"))
    try:
        conn = await asyncpg.connect(host=u.hostname, port=u.port or 5432, user=u.username, password=u.password,
                                     database=(u.path or "/").lstrip("/"), timeout=5)
        tables = await conn.fetchval("select count(*) from information_schema.tables where table_name='users'")
        await conn.close()
        ok("PostgreSQL login works")
        if tables:
            ok("database tables exist (migrations applied)")
        else:
            bad("tables missing", "cd backend; alembic upgrade head")
    except Exception as exc:  # noqa: BLE001 - diagnostics only
        bad(f"PostgreSQL login failed ({type(exc).__name__})",
            "check user/password/database in DATABASE_URL and that the same password exists in PostgreSQL")


async def check_redis(url: str) -> None:
    from redis.asyncio import Redis

    r = Redis.from_url(url, socket_connect_timeout=3, socket_timeout=3)
    try:
        await r.ping()
        ok("Redis answers PING")
    except Exception as exc:  # noqa: BLE001
        bad(f"Redis not reachable ({type(exc).__name__})", "docker start tm-redis  (or start Memurai / WSL redis)")
    finally:
        await r.aclose()


def http_ok(url: str) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=4) as r:
            return r.status < 500
    except Exception:  # noqa: BLE001
        return False


def main() -> int:
    print("TravelMate doctor\n")
    env_path = ROOT / "backend" / ".env"
    print("1. backend\\.env")
    if not env_path.exists():
        bad("backend\\.env is missing", "python scripts\\generate_env.py ; Copy-Item .env backend\\.env")
        return 1
    env = read_env(env_path)
    for key in ("SECRET_KEY", "JWT_SECRET_KEY", "DATABASE_URL", "REDIS_URL"):
        if env.get(key):
            ok(f"{key} is set")
        else:
            bad(f"{key} is empty or missing", f"add {key}=... to backend\\.env (no spaces around '=', no quotes needed)")
    if env.get("LLM_ENABLED", "false").lower() == "true":
        ok("LLM_ENABLED=true") if env.get("OPENAI_API_KEY") else bad("LLM_ENABLED=true but OPENAI_API_KEY empty",
                                                                    "put your own key in backend\\.env")
    else:
        print("  NOTE  LLM_ENABLED is not true: real AI planning is OFF (set LLM_ENABLED=true and OPENAI_API_KEY)")
    if "localhost" in env.get("DATABASE_URL", "") + env.get("REDIS_URL", ""):
        print("  NOTE  URLs use 'localhost'; on Windows prefer 127.0.0.1 (IPv6 ::1 can time out)")

    print("\n2. data stores")
    if env.get("DATABASE_URL"):
        asyncio.run(check_db(env["DATABASE_URL"]))
    if env.get("REDIS_URL"):
        asyncio.run(check_redis(env["REDIS_URL"]))

    print("\n3. services")
    if http_ok("http://127.0.0.1:8000/health"):
        ok("API answers on http://127.0.0.1:8000")
        if http_ok("http://127.0.0.1:8000/health/ready"):
            ok("API reports ready (DB + Redis)")
        else:
            bad("API is up but NOT ready", "open http://127.0.0.1:8000/health/ready to see which dependency is down")
    else:
        bad("API is not running on port 8000", "start the API terminal; read its error")
    if port_open("127.0.0.1", 8501):
        ok("frontend listening on 8501")
    else:
        bad("frontend not running on port 8501", "start the Frontend terminal")
    print("  NOTE  the worker cannot be probed from here; its terminal must say 'Starting worker'")

    print("\nRESULT:", "everything checked is fine" if not BAD else f"{len(BAD)} problem(s) above; fix the first one first")
    return 1 if BAD else 0


if __name__ == "__main__":
    sys.exit(main())

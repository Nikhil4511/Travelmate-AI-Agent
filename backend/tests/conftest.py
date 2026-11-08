"""Shared fixtures.

`redis_url` / `postgres_url` start REAL throw-away server processes on free local ports
(no mocks), and skip with a clear reason if the binaries are not installed.
"""

from __future__ import annotations

import os
import pwd
import shutil
import socket
import subprocess
import tempfile
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from app.core.config import Settings

PG_BIN_GLOB = Path("/usr/lib/postgresql")


def make_settings(**overrides: Any) -> Settings:
    """Valid test settings, isolated from the real environment and any .env file."""
    values: dict[str, Any] = {
        "environment": "test",
        "secret_key": "s" * 40,
        "jwt_secret_key": "j" * 40,
        "llm_enabled": False,
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


@pytest.fixture(autouse=True)
def _isolate_env(monkeypatch: pytest.MonkeyPatch) -> None:
    names = {name.upper() for name in Settings.model_fields}
    for key in list(os.environ):
        if key.upper() in names:
            monkeypatch.delenv(key, raising=False)


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _wait_for_port(port: int, timeout: float = 20.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with socket.socket() as s:
            s.settimeout(0.3)
            if s.connect_ex(("127.0.0.1", port)) == 0:
                return
        time.sleep(0.1)
    raise TimeoutError(f"port {port} did not open")


@pytest.fixture(scope="session")
def redis_url() -> Iterator[str]:
    binary = shutil.which("redis-server")
    if not binary:
        pytest.skip("BLOCKED: redis-server not installed")
    port = _free_port()
    with tempfile.TemporaryDirectory() as tmp:
        proc = subprocess.Popen(  # noqa: S603
            [binary, "--port", str(port), "--bind", "127.0.0.1", "--save", "", "--dir", tmp],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        try:
            _wait_for_port(port)
            yield f"redis://127.0.0.1:{port}/0"
        finally:
            proc.terminate()
            proc.wait(timeout=10)


@pytest.fixture(scope="session")
def postgres_url() -> Iterator[str]:
    bins = sorted(PG_BIN_GLOB.glob("*/bin/initdb"))
    if not bins:
        pytest.skip("BLOCKED: PostgreSQL server binaries not installed")
    bin_dir = bins[-1].parent
    port = _free_port()
    as_root = os.geteuid() == 0  # postgres refuses to run as root
    if as_root:
        try:
            pwd.getpwnam("postgres")
        except KeyError:
            pytest.skip("BLOCKED: running as root and no 'postgres' OS user to drop privileges to")
    with tempfile.TemporaryDirectory() as tmp:
        data = Path(tmp) / "data"
        sock = Path(tmp) / "sock"
        sock.mkdir()
        if as_root:
            shutil.chown(tmp, user="postgres")
            shutil.chown(sock, user="postgres")
        prefix = ["runuser", "-u", "postgres", "--"] if as_root else []
        subprocess.run(  # noqa: S603
            [*prefix, str(bin_dir / "initdb"), "-D", str(data), "-U", "travelmate", "--auth=trust", "-E", "UTF8"],
            check=True, capture_output=True,
        )
        server = subprocess.Popen(  # noqa: S603
            [*prefix, str(bin_dir / "postgres"), "-D", str(data), "-p", str(port),
             "-c", "listen_addresses=127.0.0.1", "-k", str(sock)],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        try:
            _wait_for_port(port)
            time.sleep(1.0)  # accepts TCP slightly before it accepts queries
            yield f"postgresql+asyncpg://travelmate@127.0.0.1:{port}/postgres"
        finally:
            server.terminate()
            server.wait(timeout=20)

"""Start REAL throw-away PostgreSQL / Redis processes on free local ports (no mocks).

Used by tests and by one-off tooling (e.g. generating migrations). Raises Unavailable when the
server binaries are not installed so callers can skip with a clear reason instead of faking it.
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
from contextlib import contextmanager
from pathlib import Path

PG_BIN_GLOB = Path("/usr/lib/postgresql")


class Unavailable(RuntimeError):
    """A required server binary is not installed in this environment."""


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def wait_for_port(port: int, timeout: float = 20.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with socket.socket() as s:
            s.settimeout(0.3)
            if s.connect_ex(("127.0.0.1", port)) == 0:
                return
        time.sleep(0.1)
    raise TimeoutError(f"port {port} did not open")


@contextmanager
def redis_server() -> Iterator[str]:
    binary = shutil.which("redis-server")
    if not binary:
        raise Unavailable("redis-server not installed")
    port = free_port()
    with tempfile.TemporaryDirectory() as tmp:
        proc = subprocess.Popen(  # noqa: S603
            [binary, "--port", str(port), "--bind", "127.0.0.1", "--save", "", "--dir", tmp],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        try:
            wait_for_port(port)
            yield f"redis://127.0.0.1:{port}/0"
        finally:
            proc.terminate()
            proc.wait(timeout=10)


@contextmanager
def postgres_server() -> Iterator[str]:
    """Yield a postgresql+asyncpg URL for the default 'postgres' database (superuser 'travelmate', trust auth)."""
    bins = sorted(PG_BIN_GLOB.glob("*/bin/initdb"))
    if not bins:
        raise Unavailable("PostgreSQL server binaries not installed")
    bin_dir = bins[-1].parent
    as_root = os.geteuid() == 0  # postgres refuses to run as root
    if as_root:
        try:
            pwd.getpwnam("postgres")
        except KeyError as exc:
            raise Unavailable("running as root and no 'postgres' OS user to drop privileges to") from exc
    port = free_port()
    with tempfile.TemporaryDirectory() as tmp:
        data, sock = Path(tmp) / "data", Path(tmp) / "sock"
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
            wait_for_port(port)
            time.sleep(1.0)  # accepts TCP slightly before it accepts queries
            yield f"postgresql+asyncpg://travelmate@127.0.0.1:{port}/postgres"
        finally:
            server.terminate()
            server.wait(timeout=20)

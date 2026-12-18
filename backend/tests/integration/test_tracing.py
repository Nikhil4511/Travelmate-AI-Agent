"""Tracing against a LOCAL capture server that speaks LangSmith's ingest paths.

Proves what we SEND (redaction, metadata, auth header, sampling) and that a broken or disabled LangSmith cannot affect
planning. It does NOT prove LangSmith's cloud accepts our payloads: that is `scripts/live_langsmith_check.py` (needs a key).
"""

from __future__ import annotations

import asyncio
import os
import threading
import time
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from pydantic import SecretStr

from app.observability import tracing as tracing_module
from app.observability.tracing import configure_tracing, get_tracing
from tests.conftest import make_settings
from tests.unit.test_workflow import HAPPY, make

pytestmark = pytest.mark.integration
MARKER = "ZQXPLORE-ISLAND"
EMAIL = "traveller.secret@example.com"
USER_TEXT = f"Trip to Lisbon {MARKER}, contact {EMAIL}, key sk-proj-abcdefghijklmnop1234"


class Capture(BaseHTTPRequestHandler):
    seen: list[tuple[str, str | None, bytes]] = []

    def log_message(self, *_: object) -> None:
        pass

    def _ok(self) -> None:
        self.send_response(200)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"{}")

    def do_POST(self) -> None:  # noqa: N802
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        type(self).seen.append((self.path, self.headers.get("x-api-key"), body))
        self._ok()

    do_PATCH = do_POST  # noqa: N815

    def do_GET(self) -> None:  # noqa: N802
        self._ok()


@pytest.fixture
def server() -> Iterator[str]:
    Capture.seen = []
    httpd = HTTPServer(("127.0.0.1", 0), Capture)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_port}"
    httpd.shutdown()


@pytest.fixture(autouse=True)
def restore_tracing() -> Iterator[None]:
    before = (tracing_module._current, dict(os.environ))
    yield
    tracing_module._current = before[0]
    os.environ.clear()
    os.environ.update(before[1])


def settings(endpoint: str, **over):  # type: ignore[no-untyped-def]
    return make_settings(langsmith_tracing=True, langsmith_api_key=SecretStr("lsv2_test_key_123456"),
                         langsmith_endpoint=endpoint, langsmith_project="proj-test", **over)


async def run_workflow(user_text: str = USER_TEXT):  # type: ignore[no-untyped-def]
    from app.agents.langgraph.graph import run_config

    graph, model, _ = make(HAPPY)
    with get_tracing().scope("planning_run", travelmate_run_id="run-123"):
        out = await graph.ainvoke({"user_text": user_text, "today": "2026-11-09"}, run_config("t-trace"))
    return out, model


async def captured(tracing) -> str:  # type: ignore[no-untyped-def]
    await tracing.flush()
    await asyncio.sleep(0.3)
    return b"\n".join(body for _, _, body in Capture.seen).decode("utf-8", "replace")


async def test_default_redaction_hides_user_and_model_text_but_keeps_structure(server: str) -> None:
    tracing = configure_tracing(settings(server))
    out, _ = await run_workflow()
    assert out["plan"]["status"] == "complete"
    payload = await captured(tracing)
    assert Capture.seen and all(key == "lsv2_test_key_123456" for _, key, _ in Capture.seen)
    assert MARKER not in payload and EMAIL not in payload and "abcdefghijklmnop1234" not in payload
    assert "proj-test" in payload and "run-123" in payload and "planning_run" in payload
    assert "[hidden:" in payload


async def test_content_mode_keeps_text_but_still_masks_secrets(server: str) -> None:
    tracing = configure_tracing(settings(server, trace_redaction_enabled=False))
    await run_workflow()
    payload = await captured(tracing)
    assert MARKER in payload                                                   # opt-in: text is visible
    assert EMAIL not in payload and "abcdefghijklmnop1234" not in payload      # secrets/PII masked regardless


async def test_disabled_sends_nothing_even_if_the_environment_says_otherwise(server: str) -> None:
    os.environ.update({"LANGSMITH_TRACING": "true", "LANGSMITH_API_KEY": "k", "LANGSMITH_ENDPOINT": server})
    tracing = configure_tracing(make_settings(langsmith_tracing=False))
    out, _ = await run_workflow()
    assert out["plan"]["status"] == "complete" and not tracing.enabled
    await tracing.flush()
    await asyncio.sleep(0.3)
    assert Capture.seen == [] and os.environ["LANGSMITH_TRACING"] == "false"


async def test_unreachable_langsmith_does_not_break_or_slow_planning() -> None:
    tracing = configure_tracing(settings("http://127.0.0.1:9"))              # nothing listens on the discard port
    started = time.perf_counter()
    out, _ = await run_workflow()
    assert out["plan"]["status"] == "complete"
    await tracing.flush()
    assert time.perf_counter() - started < 15


async def test_sampling_rate_zero_sends_no_traces(server: str) -> None:
    tracing = configure_tracing(settings(server, langsmith_sample_rate=0.0))
    await run_workflow()
    payload = await captured(tracing)
    assert "planning_run" not in payload


def test_config_rules() -> None:
    from app.core.config import validate_settings
    from app.core.exceptions import ConfigError

    with pytest.raises(ConfigError, match="LANGSMITH_API_KEY"):
        validate_settings(make_settings(langsmith_tracing=True))
    with pytest.raises(ConfigError, match="TRACE_REDACTION_ENABLED"):
        validate_settings(make_settings(environment="production", langsmith_tracing=True,
                                        langsmith_api_key=SecretStr("k"), trace_redaction_enabled=False))
    with pytest.raises(ConfigError, match="LANGSMITH_ENDPOINT"):
        validate_settings(make_settings(langsmith_tracing=True, langsmith_api_key=SecretStr("k"),
                                        langsmith_endpoint="ftp://x"))
    validate_settings(make_settings(langsmith_tracing=False, trace_redaction_enabled=False))

"""LangSmith tracing, configured once per process and impossible to break the product.

- Off by default. When off, tracing is explicitly disabled (stray LANGSMITH_*/LANGCHAIN_* environment variables in the
  container cannot turn it on behind our back).
- When on, a dedicated `langsmith.Client` is used (never the global one) with redaction hooks and sampling.
- Trace metadata carries ids that are random UUIDs (run id, trip id) and the app version, never an e-mail or user id.
- LangSmith outages, slow networks and bad keys only produce log lines: the client sends in a background thread and
  `flush()` is time-boxed.
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

import structlog
from langsmith import Client, tracing_context

from app import __version__
from app.core.config import Settings
from app.observability.redaction import build_hooks

log = structlog.get_logger("tracing")
FLUSH_TIMEOUT_SECONDS = 5.0


@dataclass(frozen=True)
class Tracing:
    enabled: bool
    client: Client | None = None
    project: str = ""
    environment: str = ""
    redaction: bool = True

    @contextmanager
    def scope(self, name: str, **metadata: Any) -> Iterator[None]:
        """Everything run inside belongs to one named trace tree (or to none when tracing is off)."""
        if not self.enabled or self.client is None:
            with tracing_context(enabled=False):
                yield
            return
        meta = {"app_version": __version__, "environment": self.environment, "scope": name, **metadata}
        with tracing_context(client=self.client, enabled=True, project_name=self.project,
                             tags=["travelmate", self.environment], metadata=meta):
            yield

    async def flush(self) -> None:
        if self.client is None:
            return
        try:
            await asyncio.wait_for(asyncio.to_thread(self.client.flush), FLUSH_TIMEOUT_SECONDS)
        except Exception as exc:  # noqa: BLE001  (a tracing problem must never block shutdown)
            log.warning("tracing_flush_failed", error=type(exc).__name__)


_current = Tracing(enabled=False)


def get_tracing() -> Tracing:
    return _current


def configure_tracing(settings: Settings) -> Tracing:
    global _current  # noqa: PLW0603  (process-wide on purpose: API and worker each configure once at startup)
    if not settings.langsmith_tracing:
        for name in ("LANGSMITH_TRACING", "LANGCHAIN_TRACING_V2", "LANGSMITH_TRACING_V2", "LANGCHAIN_TRACING"):
            os.environ[name] = "false"
        _current = Tracing(enabled=False)
        log.info("tracing_disabled")
        return _current
    hide_inputs, hide_outputs = build_hooks(settings.trace_redaction_enabled)
    client = Client(
        api_url=settings.langsmith_endpoint or None,
        api_key=settings.langsmith_api_key.get_secret_value(),
        hide_inputs=hide_inputs, hide_outputs=hide_outputs,
        tracing_sampling_rate=settings.langsmith_sample_rate,
    )
    _current = Tracing(True, client, settings.langsmith_project, settings.environment,
                       settings.trace_redaction_enabled)
    log.info("tracing_enabled", project=settings.langsmith_project, redaction=settings.trace_redaction_enabled,
             sample_rate=settings.langsmith_sample_rate, custom_endpoint=bool(settings.langsmith_endpoint))
    return _current


def trace_scope(name: str, **metadata: Any) -> Any:
    return get_tracing().scope(name, **metadata)

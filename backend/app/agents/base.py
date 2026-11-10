"""Shared agent plumbing: result envelope, run metadata, and uniform handling of expected failures.

Agents never raise for EXPECTED failures (provider down, model refused, bad model output): they return a FAILED result
with a user-safe message, so the workflow (Phase 6) can route around them. Programming errors still propagate.
"""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from enum import StrEnum

import structlog

from app.core.exceptions import AppError
from app.llm.usage import LLMUsage

log = structlog.get_logger("agents")


class AgentStatus(StrEnum):
    OK = "ok"
    NEEDS_INPUT = "needs_input"   # the request is incomplete: ask the user, do not guess
    FAILED = "failed"


@dataclass(frozen=True)
class AgentRun:
    """Metadata for one agent execution. Becomes a row in agent_execution_logs in Phase 6."""

    agent: str
    status: AgentStatus
    duration_ms: int
    tokens_in: int = 0
    tokens_out: int = 0
    error_code: str | None = None


@dataclass
class AgentResult[T]:
    run: AgentRun
    data: T | None = None
    warnings: list[str] = field(default_factory=list)
    error: str | None = None            # user-safe message when FAILED
    usages: list[LLMUsage] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.run.status is AgentStatus.OK


async def execute[T](
    agent: str, body: Callable[[], Awaitable[AgentResult[T]]],
) -> AgentResult[T]:
    """Time `body`, and turn expected (AppError) failures into a FAILED result."""
    started = time.perf_counter()
    try:
        result = await body()
    except AppError as exc:
        log.warning("agent_failed", agent=agent, error_code=exc.error_code)
        return AgentResult(
            run=AgentRun(agent, AgentStatus.FAILED, _ms(started), error_code=exc.error_code), error=exc.message,
        )
    duration = _ms(started)
    run = AgentRun(
        agent, result.run.status, duration,
        tokens_in=sum(u.tokens_in for u in result.usages), tokens_out=sum(u.tokens_out for u in result.usages),
        error_code=result.run.error_code,
    )
    log.info("agent_done", agent=agent, status=run.status.value, duration_ms=duration)
    result.run = run
    return result


def ok[T](agent: str, data: T, *, warnings: list[str] | None = None,
          usages: list[LLMUsage] | None = None) -> AgentResult[T]:
    return AgentResult(run=AgentRun(agent, AgentStatus.OK, 0), data=data, warnings=warnings or [],
                       usages=usages or [])


def needs_input[T](agent: str, missing: list[str]) -> AgentResult[T]:
    """The request lacks what this agent needs. Asking the user is correct; guessing is not."""
    return AgentResult(
        run=AgentRun(agent, AgentStatus.NEEDS_INPUT, 0),
        error="Missing information: " + ", ".join(missing), warnings=[],
    )


def failed[T](agent: str, message: str, code: str = "agent_failed") -> AgentResult[T]:
    return AgentResult(run=AgentRun(agent, AgentStatus.FAILED, 0, error_code=code), error=message)


def _ms(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)

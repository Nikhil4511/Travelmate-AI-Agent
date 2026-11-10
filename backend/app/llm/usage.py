"""Token accounting and the per-run budget."""

from __future__ import annotations

from dataclasses import dataclass, field

from app.core.exceptions import LLMBudgetExceeded


@dataclass(frozen=True, slots=True)
class LLMUsage:
    """What one gateway call cost. Becomes a row in agent_execution_logs (Phase 6)."""

    node: str
    tier: str
    model: str
    prompt_version: str
    tokens_in: int
    tokens_out: int
    latency_ms: int
    attempts: int
    estimated: bool = False  # True when the provider reported no usage and we estimated it


@dataclass
class RunBudget:
    """Token cap for one planning run, shared by every node of that run.

    The check happens BEFORE each call, so one call can overshoot by at most its own size
    (bounded by max_output_tokens plus its input). That is the accepted trade-off for not
    needing to predict token counts.
    """

    limit: int
    used: int = 0
    usages: list[LLMUsage] = field(default_factory=list)

    def check(self) -> None:
        if self.used >= self.limit:
            raise LLMBudgetExceeded()

    def record(self, usage: LLMUsage) -> None:
        self.used += usage.tokens_in + usage.tokens_out
        self.usages.append(usage)

    @property
    def remaining(self) -> int:
        return max(0, self.limit - self.used)

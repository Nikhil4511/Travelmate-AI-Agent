"""Specialist-agent adapter contract.

LangGraph nodes call specialists ONLY through this Protocol and never see ADK types.
Implementations: in-process Google ADK (Phase 7), or an HTTP client to `adk_service/`
if ADK cannot share the main environment. Swapping one for the other changes no workflow code.
"""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable

from pydantic import BaseModel, Field


class SpecialistInput(BaseModel):
    """Everything a specialist may use. Untrusted external text goes in `context` as DATA only."""

    task: str = Field(min_length=1, max_length=2000)
    context: dict[str, Any] = Field(default_factory=dict)
    run_id: str | None = None


class SpecialistOutput(BaseModel):
    """Validated, structured result. `data` is parsed into a task-specific schema by the caller."""

    data: dict[str, Any]
    sources: list[str] = Field(default_factory=list)
    tokens_in: int = 0
    tokens_out: int = 0


@runtime_checkable
class SpecialistAgent(Protocol):
    name: str

    async def run(self, request: SpecialistInput) -> SpecialistOutput: ...

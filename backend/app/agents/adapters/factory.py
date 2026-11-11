"""Builds the optional ADK specialists from settings. Returns None when ADK is off (the default)."""

from __future__ import annotations

from app.agents.adapters.base import SpecialistAgent
from app.core.config import Settings


def build_destination_specialist(settings: Settings) -> SpecialistAgent | None:
    if not settings.adk_enabled:
        return None
    if settings.adk_mode == "service":
        raise NotImplementedError("ADK_MODE=service (adk_service/) is planned, not built. Use ADK_MODE=in_process.")
    if not settings.llm_enabled:
        raise ValueError("ADK_ENABLED=true needs LLM_ENABLED=true and an OpenAI key")
    from app.agents.adapters.adk_specialist import AdkSpecialist  # lazy: importing ADK is slow
    from app.agents.destination_adk import SPECIALIST_NAME, build_instruction

    return AdkSpecialist(
        SPECIALIST_NAME, build_instruction(), model=settings.openai_model_fast,
        api_key=settings.openai_api_key, api_base=settings.openai_base_url,
        max_output_tokens=min(settings.llm_max_output_tokens, 2048),
    )

"""In-process Google ADK specialist, behind the SpecialistAgent Protocol.

LangGraph never sees ADK types. Each call builds a FRESH ADK agent and an in-memory session, so nothing leaks between
runs or users. The specialist has no tools unless the caller passes an explicit allow-list. The instruction is passed as
a callable so ADK does not treat `{braces}` in it as session-state placeholders.

Provider errors are mapped to the same typed LLMError hierarchy as the LangChain gateway (litellm's exceptions subclass
the openai ones), so retry and error-code handling in the workflow is identical for both paths.
"""

from __future__ import annotations

import json
import os
import re
import uuid
from collections.abc import Callable, Sequence
from typing import Any

from pydantic import SecretStr

os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")  # never fetch the price map from the network

from google.adk.agents import LlmAgent  # noqa: E402
from google.adk.models.lite_llm import LiteLlm  # noqa: E402
from google.adk.runners import Runner  # noqa: E402
from google.adk.sessions import InMemorySessionService  # noqa: E402
from google.genai import types  # noqa: E402

from app.agents.adapters.base import SpecialistInput, SpecialistOutput  # noqa: E402
from app.core.exceptions import LLMInvalidOutput  # noqa: E402
from app.llm.errors import map_provider_error  # noqa: E402

MAX_ANSWER_CHARS = 20_000
_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


def parse_json_object(text: str) -> dict[str, Any]:
    """The model's final text must be ONE JSON object (optionally in a code fence). Anything else is invalid output."""
    if len(text) > MAX_ANSWER_CHARS:
        raise LLMInvalidOutput("The AI answer was too long.")
    try:
        value = json.loads(_FENCE.sub("", text.strip()))
    except ValueError:
        raise LLMInvalidOutput("The AI answer was not valid JSON.") from None
    if not isinstance(value, dict):
        raise LLMInvalidOutput("The AI answer was not a JSON object.")
    return value


class AdkSpecialist:
    def __init__(
        self,
        name: str,
        instruction: str,
        *,
        model: str,
        api_key: SecretStr,
        api_base: str = "",
        max_output_tokens: int = 2048,
        tools: Sequence[Callable[..., Any]] = (),
    ) -> None:
        if not model:
            raise ValueError("model is required")
        self.name = name
        self._instruction = instruction
        self._model = model
        self._api_key = api_key
        self._api_base = api_base
        self._max_output_tokens = max_output_tokens
        self._tools = list(tools)

    def _agent(self) -> LlmAgent:
        kwargs: dict[str, Any] = {"model": f"openai/{self._model}", "api_key": self._api_key.get_secret_value()}
        if self._api_base:
            kwargs["api_base"] = self._api_base
        text = self._instruction
        return LlmAgent(
            name=self.name,
            model=LiteLlm(**kwargs),
            instruction=lambda _ctx: text,   # callable: no {placeholder} substitution
            tools=self._tools,
            generate_content_config=types.GenerateContentConfig(max_output_tokens=self._max_output_tokens),
        )

    async def run(self, request: SpecialistInput) -> SpecialistOutput:
        service = InMemorySessionService()
        session_id = uuid.uuid4().hex
        await service.create_session(app_name="travelmate", user_id="specialist", session_id=session_id)
        runner = Runner(agent=self._agent(), app_name="travelmate", session_service=service)
        message = types.Content(role="user", parts=[types.Part(text=request.task)])
        answer, tokens_in, tokens_out = "", 0, 0
        try:
            async for event in runner.run_async(user_id="specialist", session_id=session_id, new_message=message):
                usage = event.usage_metadata
                if usage is not None and not event.partial:
                    tokens_in += usage.prompt_token_count or 0
                    tokens_out += usage.candidates_token_count or 0
                if event.is_final_response() and event.content and event.content.parts:
                    answer = "".join(part.text or "" for part in event.content.parts)
        except Exception as exc:  # noqa: BLE001 - mapped to a typed error; provider text is never forwarded
            raise map_provider_error(exc) from None
        return SpecialistOutput(data=parse_json_object(answer), tokens_in=tokens_in, tokens_out=tokens_out)

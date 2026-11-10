"""A scripted chat model: replays queued answers or raises queued exceptions, and records what it was asked."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from typing import Any

from langchain_core.callbacks import AsyncCallbackManagerForLLMRun, CallbackManagerForLLMRun
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult


def ai(
    text: str = "", *, tokens: tuple[int, int] | None = (10, 5), refusal: str | None = None,
    finish: str = "stop", tool_calls: list[dict[str, Any]] | None = None,
) -> AIMessage:
    msg = AIMessage(
        content=text,
        tool_calls=tool_calls or [],
        additional_kwargs={"refusal": refusal} if refusal else {},
        response_metadata={"finish_reason": finish, "model_name": "fake-model"},
    )
    if tokens:
        msg.usage_metadata = {"input_tokens": tokens[0], "output_tokens": tokens[1], "total_tokens": sum(tokens)}
    return msg


class ScriptedChatModel(BaseChatModel):
    script: list[Any]                       # AIMessage to return, or an Exception instance to raise
    calls: list[dict[str, Any]] = []        # one entry per call: the messages and bound kwargs
    hang: bool = False                      # never answer (for timeout tests)
    bound: dict[str, Any] = {}

    @property
    def _llm_type(self) -> str:
        return "scripted-fake"

    def bind_tools(self, tools: Sequence[Any], **kwargs: Any) -> ScriptedChatModel:
        return self.model_copy(update={"bound": {**self.bound, "tools": [getattr(t, "name", t) for t in tools]}})

    def _next(self, messages: list[BaseMessage], kwargs: dict[str, Any]) -> ChatResult:
        self.calls.append({"messages": messages, "kwargs": {**self.bound, **kwargs}})
        if not self.script:
            raise AssertionError("fake model has no scripted answer left")
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return ChatResult(generations=[ChatGeneration(message=item)])

    def _generate(
        self, messages: list[BaseMessage], stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None, **kwargs: Any,
    ) -> ChatResult:
        return self._next(messages, kwargs)

    async def _agenerate(
        self, messages: list[BaseMessage], stop: list[str] | None = None,
        run_manager: AsyncCallbackManagerForLLMRun | None = None, **kwargs: Any,
    ) -> ChatResult:
        if self.hang:
            await asyncio.sleep(3600)
        return self._next(messages, kwargs)

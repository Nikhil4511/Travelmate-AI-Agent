"""Bounded tool-calling loop: model asks for tools, we run them, the model answers.

Hard limits: at most `max_steps` model rounds, `max_calls_per_step` tool calls per round, every call goes through the
gateway (timeouts, retries, budget), and a tool can only be one that the caller registered.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

import structlog
from langchain_core.messages import BaseMessage, ToolCall, ToolMessage
from langchain_core.tools import BaseTool

from app.agents.prompts import Prompt, untrusted
from app.core.exceptions import LLMInvalidOutput
from app.llm.gateway import LLMGateway, LLMResult, Tier, message_text
from app.llm.usage import LLMUsage, RunBudget

log = structlog.get_logger("llm.tools")
MAX_ARG_BYTES = 4_000


async def run_with_tools(
    gateway: LLMGateway,
    prompt: Prompt,
    variables: dict[str, Any],
    tools: list[BaseTool],
    *,
    node: str,
    tier: Tier = "fast",
    budget: RunBudget | None = None,
    max_steps: int = 4,
    max_calls_per_step: int = 4,
) -> LLMResult[str]:
    registry = {t.name: t for t in tools}
    # Some OpenAI models reject function tools while reasoning is on (HTTP 400), so tool rounds run with it off.
    runnable = gateway.model(tier).bind_tools(tools, reasoning_effort="none")
    messages: list[BaseMessage] = prompt.render(**variables)
    usages: list[LLMUsage] = []

    for _ in range(max_steps):
        response, usage = await gateway.invoke(
            runnable, messages, node=node, tier=tier, prompt_tag=prompt.tag, budget=budget
        )
        usages.append(usage)
        if not response.tool_calls:
            return LLMResult(message_text(response), usages)
        messages.append(response)
        calls = response.tool_calls[:max_calls_per_step]
        results = await asyncio.gather(*(_run_one(registry, call, node) for call in calls))
        for call, content in zip(calls, results, strict=True):
            messages.append(ToolMessage(content=content, tool_call_id=call["id"], name=call["name"]))
        for call in response.tool_calls[max_calls_per_step:]:   # every call id must be answered
            messages.append(ToolMessage(content=_error(call["name"], "too many tool calls in one step"),
                                        tool_call_id=call["id"], name=call["name"]))
    log.warning("tool_loop_step_limit", node=node, max_steps=max_steps)
    raise LLMInvalidOutput("The AI service kept requesting tools without answering.")


def _error(name: str, message: str) -> str:
    return untrusted(f"tool.{name}"[:40], json.dumps({"status": "failed", "error": message}))


async def _run_one(registry: dict[str, BaseTool], call: ToolCall, node: str) -> str:
    name, args = str(call["name"]), call.get("args") or {}
    tool = registry.get(name)
    if tool is None:                                           # the model invented a tool: tell it, do nothing else
        log.warning("tool_unknown", node=node, tool=name[:40])
        return _error("unknown", "no such tool")
    if len(json.dumps(args, default=str)) > MAX_ARG_BYTES:
        return _error(name, "arguments too large")
    try:
        # Tools validate their own arguments (args_schema) and turn provider failures into messages.
        return str(await tool.ainvoke(args))
    except Exception as exc:                                   # a tool bug must not crash the whole run
        log.error("tool_crashed", node=node, tool=name, exception=type(exc).__name__)
        return _error(name, "the tool failed")

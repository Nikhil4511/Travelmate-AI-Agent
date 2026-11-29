"""The ONE place that talks to the model provider.

Agents never build their own client. The gateway gives every call the same: tier-based model choice, hard
timeouts, bounded retries with jittered backoff (transient errors only), typed errors, per-run token budget,
structured-output validation with one repair attempt, usage accounting, and secret-free logs.

Structured output uses OpenAI's strict `response_format=json_schema` and parses the answer with the Pydantic
model ourselves, so a malformed answer can be repaired (the bad text is shown back to the model with the
validation errors) and token usage is always captured.
"""

from __future__ import annotations

import asyncio
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any, Literal

import structlog
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from langchain_core.runnables import Runnable
from langchain_openai import ChatOpenAI
from openai.lib._pydantic import to_strict_json_schema  # private module: pinned by the lock file, guarded by a test
from pydantic import BaseModel, ValidationError
from tenacity import AsyncRetrying, retry_if_exception, stop_after_attempt, wait_exponential_jitter

from app.agents.prompts import Prompt
from app.core.config import Settings
from app.core.exceptions import (
    LLMContentFilter,
    LLMDisabled,
    LLMError,
    LLMInvalidOutput,
    LLMTimeout,
)
from app.llm.errors import log_fields, map_provider_error
from app.llm.usage import LLMUsage, RunBudget

Tier = Literal["fast", "reasoning"]
MAX_REPAIRS = 1  # one corrective round trip for malformed structured output, then fail
log = structlog.get_logger("llm")

ModelFactory = Callable[[Tier], BaseChatModel]


@dataclass(frozen=True)
class LLMResult[T]:
    data: T
    usages: list[LLMUsage] = field(default_factory=list)

    @property
    def tokens_in(self) -> int:
        return sum(u.tokens_in for u in self.usages)

    @property
    def tokens_out(self) -> int:
        return sum(u.tokens_out for u in self.usages)


@lru_cache(maxsize=128)
def response_format_for(schema: type[BaseModel]) -> dict[str, Any]:
    name = re.sub(r"[^A-Za-z0-9_-]", "_", schema.__name__)[:64]
    return {
        "type": "json_schema",
        "json_schema": {"name": name, "strict": True, "schema": to_strict_json_schema(schema)},
    }


def message_text(message: BaseMessage) -> str:
    content = message.content
    if isinstance(content, str):
        return content
    return "".join(part.get("text", "") if isinstance(part, dict) else str(part) for part in content)


def _repair_request(error: ValidationError) -> str:
    # Field paths and rule messages only: never echo the rejected values back.
    problems = "; ".join(
        f"{'.'.join(str(p) for p in e['loc']) or 'output'}: {e['msg']}"
        for e in error.errors(include_input=False, include_url=False, include_context=False)[:6]
    )
    return (
        "Your previous answer was rejected by validation. Problems: "
        f"{problems}. Reply again with ONLY the corrected JSON object."
    )


class LLMGateway:
    def __init__(
        self,
        settings: Settings,
        *,
        model_factory: ModelFactory | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._settings = settings
        self._factory = model_factory or self._build_openai_model
        self._sleep = sleep
        self._models: dict[Tier, BaseChatModel] = {}

    # ------------------------------------------------------------------ models
    def _model_name(self, tier: Tier) -> str:
        return self._settings.openai_model_fast if tier == "fast" else self._settings.openai_model_reasoning

    def _build_openai_model(self, tier: Tier) -> BaseChatModel:
        s = self._settings
        if not s.llm_enabled:
            raise LLMDisabled()
        # No temperature on purpose: reasoning models reject it, and the provider default is fine for our schemas.
        return ChatOpenAI(
            model=self._model_name(tier),
            api_key=s.openai_api_key,
            base_url=s.openai_base_url or None,
            timeout=s.llm_timeout_seconds,
            max_retries=0,  # retries are ours, so they are counted, logged and budget-aware
            max_tokens=s.llm_max_output_tokens,
        )

    def model(self, tier: Tier) -> BaseChatModel:
        if tier not in self._models:
            self._models[tier] = self._factory(tier)
        return self._models[tier]

    # ------------------------------------------------------------------ core call
    async def invoke(
        self,
        runnable: Runnable[Any, BaseMessage],
        messages: list[BaseMessage],
        *,
        node: str,
        tier: Tier,
        prompt_tag: str,
        budget: RunBudget | None = None,
    ) -> tuple[AIMessage, LLMUsage]:
        """One logical model call: budget check, deadline, retries, error mapping, usage and logging."""
        if budget is not None:
            budget.check()
        started = time.perf_counter()
        attempts = 0
        config: Any = {"run_name": node, "tags": ["travelmate", tier], "metadata": {"prompt": prompt_tag, "node": node}}

        async def once() -> BaseMessage:
            try:
                return await runnable.ainvoke(messages, config=config)
            except LLMError:
                raise
            except Exception as exc:
                raise map_provider_error(exc) from exc

        try:
            async with asyncio.timeout(self._settings.node_timeout_seconds):
                async for attempt in AsyncRetrying(
                    stop=stop_after_attempt(self._settings.llm_max_retries + 1),
                    wait=wait_exponential_jitter(initial=0.5, max=8),
                    retry=retry_if_exception(lambda e: isinstance(e, LLMError) and e.retryable),
                    sleep=self._sleep,
                    reraise=True,
                ):
                    with attempt:
                        attempts = attempt.retry_state.attempt_number
                        response = await once()
        except TimeoutError as exc:
            log.warning("llm_call_failed", node=node, tier=tier, error_code=LLMTimeout.error_code, attempts=attempts)
            raise LLMTimeout() from exc
        except LLMError as exc:
            cause = exc.__cause__
            log.warning(
                "llm_call_failed",
                node=node, tier=tier, error_code=exc.error_code, attempts=attempts,
                **(log_fields(cause) if cause else {}),
                root_cause=_root_cause(cause),
            )
            raise

        if not isinstance(response, AIMessage):
            raise LLMInvalidOutput()
        usage = self._usage(response, messages, node, tier, prompt_tag, attempts, started)
        if budget is not None:
            budget.record(usage)
        log.info(
            "llm_call", node=node, tier=tier, model=usage.model, prompt=prompt_tag, tokens_in=usage.tokens_in,
            tokens_out=usage.tokens_out, latency_ms=usage.latency_ms, attempts=attempts, estimated=usage.estimated,
        )
        return response, usage

    def _usage(
        self, response: AIMessage, messages: list[BaseMessage], node: str, tier: Tier, prompt_tag: str,
        attempts: int, started: float,
    ) -> LLMUsage:
        meta = response.usage_metadata
        if meta:
            tokens_in, tokens_out, estimated = meta["input_tokens"], meta["output_tokens"], False
        else:  # provider reported nothing: estimate (about 4 characters per token) rather than count zero
            tokens_in = sum(len(message_text(m)) for m in messages) // 4 + 1
            tokens_out = len(message_text(response)) // 4 + 1
            estimated = True
        model = str(response.response_metadata.get("model_name") or self._model_name(tier))
        return LLMUsage(
            node=node, tier=tier, model=model, prompt_version=prompt_tag, tokens_in=tokens_in, tokens_out=tokens_out,
            latency_ms=int((time.perf_counter() - started) * 1000), attempts=attempts, estimated=estimated,
        )

    # ------------------------------------------------------------------ public operations
    async def structured[T: BaseModel](
        self,
        schema: type[T],
        prompt: Prompt,
        variables: dict[str, Any],
        *,
        node: str,
        tier: Tier = "fast",
        budget: RunBudget | None = None,
    ) -> LLMResult[T]:
        """Model answer validated into `schema`. Malformed output gets ONE repair attempt, then LLMInvalidOutput."""
        messages = prompt.render(**variables)
        runnable = self.model(tier).bind(response_format=response_format_for(schema))
        usages: list[LLMUsage] = []
        for repair in range(MAX_REPAIRS + 1):
            response, usage = await self.invoke(
                runnable, messages, node=node, tier=tier, prompt_tag=prompt.tag, budget=budget
            )
            usages.append(usage)
            if response.additional_kwargs.get("refusal"):
                raise LLMContentFilter()
            if response.response_metadata.get("finish_reason") == "length":
                raise LLMInvalidOutput("The AI answer was cut off before it finished.")
            try:
                return LLMResult(schema.model_validate_json(message_text(response)), usages)
            except ValidationError as exc:
                log.warning("llm_output_invalid", node=node, prompt=prompt.tag, repair_round=repair)
                if repair == MAX_REPAIRS:
                    raise LLMInvalidOutput() from exc
                messages = [*messages, response, HumanMessage(content=_repair_request(exc))]
        raise LLMInvalidOutput()  # unreachable; keeps the type checker honest

    async def text(
        self, prompt: Prompt, variables: dict[str, Any], *, node: str, tier: Tier = "fast",
        budget: RunBudget | None = None,
    ) -> LLMResult[str]:
        response, usage = await self.invoke(
            self.model(tier), prompt.render(**variables), node=node, tier=tier, prompt_tag=prompt.tag, budget=budget
        )
        if response.additional_kwargs.get("refusal"):
            raise LLMContentFilter()
        return LLMResult(message_text(response), [usage])


def _root_cause(exc: BaseException | None) -> str:
    """Innermost exception as 'Type: short message' so a network failure says what actually broke (no payloads)."""
    seen = 0
    while exc is not None and seen < 8:
        nxt = exc.__cause__ or exc.__context__
        if nxt is None:
            break
        exc, seen = nxt, seen + 1
    return f"{type(exc).__name__}: {str(exc)[:160]}" if exc is not None else ""

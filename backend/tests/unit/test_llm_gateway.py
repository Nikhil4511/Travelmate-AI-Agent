from datetime import date

import httpx
import openai
import pytest
from langchain_core.messages import HumanMessage
from pydantic import BaseModel

from app.agents.prompts import load_prompt, parse_prompt
from app.core.exceptions import (
    LLMAuthError,
    LLMBudgetExceeded,
    LLMContentFilter,
    LLMDisabled,
    LLMError,
    LLMInvalidOutput,
    LLMQuotaError,
    LLMRateLimit,
    LLMTimeout,
    LLMUnavailable,
)
from app.llm import LLMGateway, RunBudget, response_format_for
from app.llm.errors import map_provider_error
from app.schemas.intent import TripIntent
from tests.conftest import make_settings
from tests.fakes import ScriptedChatModel, ai

REQ = httpx.Request("POST", "https://api.openai.com/v1/chat/completions")


def status_error(cls, code: int, body: dict | None = None):
    return cls("boom sk-SECRETSECRET1234", response=httpx.Response(code, request=REQ), body=body)


class Answer(BaseModel):
    city: str
    days: int


PROMPT = parse_prompt("t", 1, "### SYSTEM\nhelp\n### HUMAN\n{q}")
GOOD = '{"city": "Lisbon", "days": 3}'


def make_gateway(script, **overrides):
    sleeps: list[float] = []

    async def no_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    model = ScriptedChatModel(script=list(script), calls=[])
    gw = LLMGateway(make_settings(**overrides), model_factory=lambda tier: model, sleep=no_sleep)
    return gw, model, sleeps


# ------------------------------------------------------------------ structured output
async def test_structured_returns_validated_model_and_usage():
    gw, model, _ = make_gateway([ai(GOOD, tokens=(100, 20))])
    result = await gw.structured(Answer, PROMPT, {"q": "hi"}, node="n")
    assert result.data == Answer(city="Lisbon", days=3)
    assert (result.tokens_in, result.tokens_out) == (100, 20)
    usage = result.usages[0]
    assert usage.model == "fake-model" and usage.prompt_version.startswith("t@v1#") and not usage.estimated
    rf = model.calls[0]["kwargs"]["response_format"]                       # strict json_schema was requested
    assert rf["type"] == "json_schema" and rf["json_schema"]["strict"] is True


async def test_malformed_output_gets_one_repair_without_echoing_the_bad_values():
    gw, model, _ = make_gateway([ai('{"city": "Lisbon", "days": "SECRET-VALUE"}'), ai(GOOD)])
    result = await gw.structured(Answer, PROMPT, {"q": "hi"}, node="n")
    assert result.data.days == 3 and len(result.usages) == 2
    repair = model.calls[1]["messages"][-1]
    assert isinstance(repair, HumanMessage) and "days" in repair.content and "SECRET-VALUE" not in repair.content


async def test_second_malformed_answer_fails_typed_not_forever():
    gw, model, _ = make_gateway([ai("not json"), ai("still not json"), ai(GOOD)])
    with pytest.raises(LLMInvalidOutput):
        await gw.structured(Answer, PROMPT, {"q": "hi"}, node="n")
    assert len(model.calls) == 2                                           # exactly one repair, then stop


async def test_refusal_and_truncation_are_not_retried_or_repaired():
    gw, model, _ = make_gateway([ai("", refusal="I can't help with that")])
    with pytest.raises(LLMContentFilter):
        await gw.structured(Answer, PROMPT, {"q": "x"}, node="n")
    gw, model, _ = make_gateway([ai('{"city": "Lis', finish="length")])
    with pytest.raises(LLMInvalidOutput, match="cut off"):
        await gw.structured(Answer, PROMPT, {"q": "x"}, node="n")
    assert len(model.calls) == 1


async def test_missing_usage_is_estimated_and_flagged_not_counted_as_zero():
    gw, _, _ = make_gateway([ai(GOOD, tokens=None)])
    result = await gw.structured(Answer, PROMPT, {"q": "hello world"}, node="n")
    assert result.usages[0].estimated and result.tokens_in > 0 and result.tokens_out > 0


# ------------------------------------------------------------------ retries and errors
async def test_transient_errors_are_retried_with_backoff_then_succeed():
    gw, model, sleeps = make_gateway([status_error(openai.RateLimitError, 429), openai.APIConnectionError(request=REQ),
                                      ai(GOOD)])
    result = await gw.structured(Answer, PROMPT, {"q": "x"}, node="n")
    assert result.usages[0].attempts == 3 and len(sleeps) == 2 and len(model.calls) == 3


async def test_retries_are_bounded_and_end_in_a_typed_error():
    gw, model, _ = make_gateway([status_error(openai.RateLimitError, 429)] * 10, llm_max_retries=2)
    with pytest.raises(LLMRateLimit):
        await gw.structured(Answer, PROMPT, {"q": "x"}, node="n")
    assert len(model.calls) == 3


@pytest.mark.parametrize("exc,expected", [
    (status_error(openai.AuthenticationError, 401), LLMAuthError),
    (status_error(openai.PermissionDeniedError, 403), LLMAuthError),
    (status_error(openai.RateLimitError, 429, {"error": {"code": "insufficient_quota"}}), LLMQuotaError),
    (status_error(openai.BadRequestError, 400), LLMError),
    (status_error(openai.BadRequestError, 400, {"error": {"code": "content_filter"}}), LLMContentFilter),
])
async def test_permanent_errors_fail_immediately_without_retry(exc, expected):
    gw, model, sleeps = make_gateway([exc, ai(GOOD)])
    with pytest.raises(expected) as info:
        await gw.structured(Answer, PROMPT, {"q": "x"}, node="n")
    assert type(info.value) is expected and len(model.calls) == 1 and not sleeps


@pytest.mark.parametrize("exc,expected", [
    (status_error(openai.InternalServerError, 500), LLMUnavailable),
    (openai.APITimeoutError(request=REQ), LLMTimeout),
    (openai.APIConnectionError(request=REQ), LLMUnavailable),
    (status_error(openai.RateLimitError, 429), LLMRateLimit),
])
def test_error_mapping_of_transient_failures(exc, expected):
    mapped = map_provider_error(exc)
    assert type(mapped) is expected and mapped.retryable


def test_user_facing_messages_never_contain_provider_text_or_keys():
    for exc in (status_error(openai.AuthenticationError, 401), status_error(openai.RateLimitError, 429),
                status_error(openai.InternalServerError, 500)):
        mapped = map_provider_error(exc)
        assert "SECRET" not in mapped.message and "sk-" not in mapped.message and "boom" not in mapped.message


def test_programming_errors_are_not_swallowed():
    with pytest.raises(ZeroDivisionError):
        map_provider_error(ZeroDivisionError())


async def test_bug_in_the_model_layer_is_not_disguised_as_an_ai_failure():
    gw, _, _ = make_gateway([KeyError("bug")])
    with pytest.raises(KeyError):
        await gw.structured(Answer, PROMPT, {"q": "x"}, node="n")


async def test_overall_deadline_maps_to_timeout():
    settings = make_settings()
    settings.node_timeout_seconds = 0.05                                    # type: ignore[assignment]
    model = ScriptedChatModel(script=[], calls=[], hang=True)
    gw = LLMGateway(settings, model_factory=lambda tier: model)
    with pytest.raises(LLMTimeout):
        await gw.structured(Answer, PROMPT, {"q": "x"}, node="n")


# ------------------------------------------------------------------ budget, tiers, disabled
async def test_budget_is_charged_and_blocks_the_next_call():
    gw, model, _ = make_gateway([ai(GOOD, tokens=(600, 500)), ai(GOOD)])
    budget = RunBudget(limit=1_000)
    await gw.structured(Answer, PROMPT, {"q": "x"}, node="a", budget=budget)
    assert budget.used == 1_100 and budget.remaining == 0 and len(budget.usages) == 1
    with pytest.raises(LLMBudgetExceeded):
        await gw.structured(Answer, PROMPT, {"q": "x"}, node="b", budget=budget)
    assert len(model.calls) == 1                                           # refused BEFORE spending anything


async def test_tiers_use_their_own_model_and_models_are_built_once():
    built: list[str] = []

    def factory(tier):
        built.append(tier)
        return ScriptedChatModel(script=[ai("ok"), ai("ok")], calls=[])

    gw = LLMGateway(make_settings(), model_factory=factory)
    await gw.text(PROMPT, {"q": "x"}, node="n", tier="fast")
    await gw.text(PROMPT, {"q": "x"}, node="n", tier="fast")
    await gw.text(PROMPT, {"q": "x"}, node="n", tier="reasoning")
    assert built == ["fast", "reasoning"]


async def test_disabled_llm_fails_typed_and_builds_no_client():
    gw = LLMGateway(make_settings(llm_enabled=False))
    with pytest.raises(LLMDisabled):
        await gw.text(PROMPT, {"q": "x"}, node="n")


def test_real_openai_client_is_built_with_our_retry_timeout_and_key_hidden():
    s = make_settings(llm_enabled=True, openai_api_key="sk-test-123456789", openai_model_fast="m1",
                      openai_model_reasoning="m2", llm_timeout_seconds=17)
    model = LLMGateway(s).model("fast")
    assert model.max_retries == 0 and model.request_timeout == 17 and model.model_name == "m1"
    assert "sk-test-123456789" not in repr(model)


async def test_text_returns_plain_answer_and_usage():
    gw, _, _ = make_gateway([ai("hello", tokens=(3, 2))])
    result = await gw.text(PROMPT, {"q": "x"}, node="n")
    assert result.data == "hello" and result.tokens_out == 2


# ------------------------------------------------------------------ schemas the model must produce
def test_response_formats_are_strict_openai_schemas():
    schema = response_format_for(TripIntent)["json_schema"]["schema"]
    assert schema["additionalProperties"] is False and set(schema["required"]) == set(TripIntent.model_fields)


async def test_trip_intent_end_to_end_with_the_shipped_prompt():
    answer = ('{"destination": " Lisbon ", "origin": null, "start_date": "2027-03-01", "end_date": null, '
              '"travelers": 2, "budget_total": 3000, "currency": "eur", "interests": ["food", " "], '
              '"missing_info": ["origin city"]}')
    gw, model, _ = make_gateway([ai(answer)])
    prompt = load_prompt("extract_trip_intent", 1)
    result = await gw.structured(TripIntent, prompt, {"today": str(date(2026, 11, 9)), "request": "Lisbon for 2"},
                                 node="intent")
    d = result.data
    assert (d.destination, d.currency, d.interests, d.start_date) == ("Lisbon", "EUR", ["food"], date(2027, 3, 1))
    assert "Lisbon for 2" in model.calls[0]["messages"][1].content


@pytest.mark.parametrize("field,value", [("travelers", 0), ("travelers", 99), ("budget_total", -5),
                                         ("currency", "EURO"), ("destination", "x" * 200)])
def test_trip_intent_rejects_out_of_range_values(field, value):
    base = dict(destination=None, origin=None, start_date=None, end_date=None, travelers=None, budget_total=None,
                currency=None, interests=[], missing_info=[])
    with pytest.raises(ValueError):
        TripIntent(**{**base, field: value})

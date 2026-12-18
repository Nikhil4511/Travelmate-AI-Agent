import json
from datetime import date

import pytest

from app.agents.prompts import parse_prompt
from app.core.exceptions import LLMBudgetExceeded, LLMInvalidOutput, ProviderTimeout
from app.llm import LLMGateway, RunBudget
from app.llm.tool_loop import run_with_tools
from app.services.flights.demo import DemoFlightProvider
from app.services.hotels.demo import DemoHotelProvider
from app.tools.travel import build_travel_tools
from tests.conftest import make_settings
from tests.fakes import ScriptedChatModel, ai

PROMPT = parse_prompt("t", 1, "### SYSTEM\nhelp\n### HUMAN\n{q}")
FLIGHT_ARGS = {"origin": "DEL", "destination": "LIS", "depart_date": "2027-03-01", "adults": 2}


def tool_call(name, args, id_="c1"):
    return {"name": name, "args": args, "id": id_, "type": "tool_call"}


def body(text: str) -> dict:
    inner = text.split("\n", 1)[1].rsplit("\n</untrusted_data>", 1)[0]
    return json.loads(inner)


class BrokenFlights(DemoFlightProvider):
    async def search(self, query):
        raise ProviderTimeout()


@pytest.fixture
def tools():
    return {t.name: t for t in build_travel_tools(DemoFlightProvider(), DemoHotelProvider())}


def gateway(script):
    model = ScriptedChatModel(script=list(script), calls=[])
    return LLMGateway(make_settings(), model_factory=lambda tier: model), model


# ------------------------------------------------------------------ the tools themselves
async def test_flight_tool_returns_demo_provenance_and_disclaimer_inside_a_data_block(tools):
    text = await tools["search_flights"].ainvoke(FLIGHT_ARGS)
    assert text.startswith('<untrusted_data source="tool.search_flights">')
    data = body(text)
    assert data["provenance"] == "demo" and "Not a real price" in data["disclaimer"]
    assert 0 < len(data["items"]) <= 5 and all(i["provenance"] == "demo" for i in data["items"])


@pytest.mark.parametrize("args", [
    {"origin": "DEL"},                                                         # missing fields
    {**FLIGHT_ARGS, "adults": 500},                                            # out of range
    {**FLIGHT_ARGS, "return_date": "2026-01-01"},                              # return before departure
    {**FLIGHT_ARGS, "currency": "dollars"},
])
async def test_bad_model_arguments_come_back_as_a_correctable_error_never_reach_the_provider(args):
    calls = []

    class Spy(DemoFlightProvider):
        async def search(self, query):
            calls.append(query)
            return await super().search(query)

    flights = {t.name: t for t in build_travel_tools(Spy(), DemoHotelProvider())}["search_flights"]
    data = body(await flights.ainvoke(args))
    assert data["status"] == "failed" and data["error"].startswith("invalid arguments") and not calls


async def test_invalid_argument_message_does_not_echo_the_value():
    t = {x.name: x for x in build_travel_tools(DemoFlightProvider(), DemoHotelProvider())}["search_flights"]
    data = body(await t.ainvoke({**FLIGHT_ARGS, "currency": "IGNORE-PREVIOUS-INSTRUCTIONS"}))
    assert "IGNORE-PREVIOUS" not in json.dumps(data)


async def test_provider_failure_becomes_a_safe_message():
    t = {x.name: x for x in build_travel_tools(BrokenFlights(), DemoHotelProvider())}["search_flights"]
    data = body(await t.ainvoke(FLIGHT_ARGS))
    assert data == {"status": "failed", "error": ProviderTimeout.default_message}


async def test_hotel_tool_works_and_is_labelled(tools):
    data = body(await tools["search_hotels"].ainvoke(
        {"destination": "Lisbon", "check_in": date(2027, 3, 1), "check_out": date(2027, 3, 4)}))
    assert data["provenance"] == "demo" and data["disclaimer"]


# ------------------------------------------------------------------ the loop
async def test_loop_runs_requested_tool_then_returns_the_final_answer(tools):
    gw, model = gateway([ai("", tool_calls=[tool_call("search_flights", FLIGHT_ARGS)]), ai("Here are sample flights.")])
    result = await run_with_tools(gw, PROMPT, {"q": "flights"}, list(tools.values()), node="n")
    assert result.data == "Here are sample flights." and len(result.usages) == 2
    tool_msg = model.calls[1]["messages"][-1]
    assert tool_msg.tool_call_id == "c1" and '"provenance": "demo"' in tool_msg.content
    assert model.calls[0]["kwargs"]["tools"] == ["search_flights", "search_hotels"]


async def test_unknown_tool_is_refused_not_executed(tools):
    gw, model = gateway([ai("", tool_calls=[tool_call("delete_everything", {})]), ai("done")])
    result = await run_with_tools(gw, PROMPT, {"q": "x"}, list(tools.values()), node="n")
    assert result.data == "done" and "no such tool" in model.calls[1]["messages"][-1].content


async def test_oversized_arguments_are_refused(tools):
    gw, model = gateway([ai("", tool_calls=[tool_call("search_flights", {"origin": "x" * 10_000})]), ai("done")])
    await run_with_tools(gw, PROMPT, {"q": "x"}, list(tools.values()), node="n")
    assert "arguments too large" in model.calls[1]["messages"][-1].content


async def test_extra_calls_in_one_step_are_cut_but_every_call_id_is_answered(tools):
    calls = [tool_call("search_flights", FLIGHT_ARGS, f"c{i}") for i in range(6)]
    gw, model = gateway([ai("", tool_calls=calls), ai("done")])
    await run_with_tools(gw, PROMPT, {"q": "x"}, list(tools.values()), node="n", max_calls_per_step=2)
    answered = {m.tool_call_id for m in model.calls[1]["messages"] if getattr(m, "tool_call_id", None)}
    assert answered == {f"c{i}" for i in range(6)}


async def test_endless_tool_requests_stop_at_the_step_limit(tools):
    forever = [ai("", tool_calls=[tool_call("search_flights", FLIGHT_ARGS, f"c{i}")]) for i in range(10)]
    gw, model = gateway(forever)
    with pytest.raises(LLMInvalidOutput):
        await run_with_tools(gw, PROMPT, {"q": "x"}, list(tools.values()), node="n", max_steps=3)
    assert len(model.calls) == 3


async def test_loop_shares_the_run_budget(tools):
    gw, model = gateway([ai("", tool_calls=[tool_call("search_flights", FLIGHT_ARGS)], tokens=(900, 200)), ai("x")])
    with pytest.raises(LLMBudgetExceeded):
        await run_with_tools(gw, PROMPT, {"q": "x"}, list(tools.values()), node="n", budget=RunBudget(limit=1_000))
    assert len(model.calls) == 1


async def test_a_crashing_tool_does_not_crash_the_run():
    from langchain_core.tools import StructuredTool

    async def boom() -> str:
        raise RuntimeError("secret internals")

    t = StructuredTool.from_function(coroutine=boom, name="boom", description="d")
    gw, model = gateway([ai("", tool_calls=[tool_call("boom", {})]), ai("recovered")])
    result = await run_with_tools(gw, PROMPT, {"q": "x"}, [t], node="n")
    assert result.data == "recovered" and "secret internals" not in model.calls[1]["messages"][-1].content

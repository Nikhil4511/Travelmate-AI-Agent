"""Live check of the OpenAI integration paths we depend on. Needs YOUR key; costs a few cents at most.

Checks, in order:
  1. LangChain ChatOpenAI with structured (Pydantic) output
  2. Google ADK agent -> LiteLLM -> OpenAI, including a function-tool round trip
  3. OUR gateway: strict json_schema structured output (TripIntent) with the shipped prompt
  4. OUR gateway: bounded tool loop calling the demo flight tool (answer must keep the demo label)
  5. OUR agents: Coordinator -> Destination Research -> Itinerary against the real model (strict schemas,
     itinerary rules), then Critic, using DEMO providers for places and weather
  6. OUR LangGraph workflow end to end with the real model (supervisor, parallel research, critic, final plan),
     DEMO providers, in-memory checkpoints

Usage (from the repo root, backend venv active):
    python scripts/live_openai_check.py
Reads OPENAI_API_KEY and OPENAI_MODEL_FAST (and optionally OPENAI_MODEL_REASONING) from the environment or the
repo-root .env. Empty values in .env are ignored.
Exit codes: 0 all passed, 1 a check failed, 2 BLOCKED (no key/model configured).
The key is never printed.
"""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

if not (3, 12) <= sys.version_info[:2] < (3, 14):
    sys.exit(
        f"Python {sys.version_info.major}.{sys.version_info.minor} is not supported. "
        "Use Python 3.12 (64-bit): py -3.12 -m venv .venv"
    )

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")


class CheckFailed(Exception):
    """A live check did not meet its expectation (explicit raise, so it survives `python -O`)."""


def require(condition: object, message: str) -> None:
    if not condition:
        raise CheckFailed(message)


def safe(text: str) -> str:
    """Error text that is safe to paste into a chat: keys, bearer tokens and URL passwords are masked."""
    import re

    text = re.sub(r"sk-[A-Za-z0-9_\-*.]{4,}", "sk-[REDACTED]", text)
    text = re.sub(r"(?i)bearer\s+\S+", "Bearer [REDACTED]", text)
    return re.sub(r"(?i)(://[^:/@\s]*:)[^@\s]+@", r"\1[REDACTED]@", text)


def load_dotenv_values() -> None:
    env_file = ROOT / ".env"
    if not env_file.exists():
        return
    for line in env_file.read_text(encoding="utf-8-sig").splitlines():
        key, sep, value = line.partition("=")
        value = value.split(" #")[0].strip().strip("\"'")
        # Empty values are skipped on purpose: the OpenAI SDK treats OPENAI_BASE_URL="" as a real (broken) base URL.
        if sep and value and key.strip() and not key.startswith("#") and not os.environ.get(key.strip()):
            os.environ[key.strip()] = value


async def check_langchain(model: str) -> None:
    from langchain_openai import ChatOpenAI
    from pydantic import BaseModel

    class City(BaseModel):
        name: str
        country: str

    llm = ChatOpenAI(model=model, timeout=60, max_retries=1).with_structured_output(City)
    result = await llm.ainvoke("Give the city Lisbon and its country.")
    require(isinstance(result, City) and "portugal" in result.country.lower(), f"unexpected result: {result!r}")
    print(f"  OK  LangChain structured output -> {result.name}, {result.country}")


async def check_adk(model: str) -> None:
    from google.adk.agents import LlmAgent
    from google.adk.models.lite_llm import LiteLlm
    from google.adk.runners import Runner
    from google.adk.sessions import InMemorySessionService
    from google.genai import types

    calls: list[str] = []

    def get_city_note(city: str) -> dict[str, str]:
        """Return a short note about a city."""
        calls.append(city)
        return {"note": "famous for yellow trams"}

    agent = LlmAgent(
        name="live_check",
        model=LiteLlm(model=f"openai/{model}"),  # key is read from OPENAI_API_KEY by LiteLLM
        instruction="Always call get_city_note for the city asked about, then answer in one sentence.",
        tools=[get_city_note],
    )
    service = InMemorySessionService()
    await service.create_session(app_name="live", user_id="u", session_id="s")
    runner = Runner(agent=agent, app_name="live", session_service=service)
    final = ""
    async for event in runner.run_async(
        user_id="u", session_id="s",
        new_message=types.Content(role="user", parts=[types.Part(text="Tell me about Lisbon.")]),
    ):
        if event.is_final_response() and event.content and event.content.parts:
            final = "".join(p.text or "" for p in event.content.parts)
    require(calls, "ADK did not execute the function tool")
    require(final.strip(), "empty final answer")
    print(f"  OK  ADK + LiteLLM + tool call (tool called with {calls[0]!r}) -> {final.strip()[:80]!r}")


def make_live_settings(model: str):
    from app.core.config import Settings

    # Reads OPENAI_API_KEY / OPENAI_BASE_URL from the environment; the key is never printed.
    return Settings(_env_file=None, llm_enabled=True, openai_model_fast=model,
                    openai_model_reasoning=os.environ.get("OPENAI_MODEL_REASONING", "").strip() or model)


def make_gateway(model: str):
    from app.llm import LLMGateway

    return LLMGateway(make_live_settings(model))


async def check_gateway_structured(model: str) -> None:
    from datetime import date

    from app.agents.prompts import load_prompt
    from app.schemas.intent import TripIntent

    result = await make_gateway(model).structured(
        TripIntent, load_prompt("extract_trip_intent", 1),
        {"today": str(date.today()),
         "request": "Two of us want a week in Lisbon in March, budget 3000 euros, we love food."},
        node="live_intent",
    )
    d = result.data
    require(d.destination and "lisbon" in d.destination.lower(), f"destination not extracted: {d.destination!r}")
    require(d.travelers == 2 and d.currency == "EUR", f"fields wrong: travelers={d.travelers} currency={d.currency}")
    require(d.origin is None, f"origin was guessed instead of left empty: {d.origin!r}")
    print(f"  OK  gateway structured output -> {d.destination}, travelers={d.travelers}, missing={d.missing_info}"
          f" ({result.tokens_in}+{result.tokens_out} tokens)")


async def check_gateway_tools(model: str) -> None:
    from app.agents.prompts import parse_prompt
    from app.llm.tool_loop import run_with_tools
    from app.services.flights.demo import DemoFlightProvider
    from app.services.hotels.demo import DemoHotelProvider
    from app.tools.travel import build_travel_tools

    # This step tests the model's tool loop, so it always uses the demo providers (no SerpApi credits spent).
    tools = build_travel_tools(DemoFlightProvider(), DemoHotelProvider())
    prompt = parse_prompt("live_tools", 1, "### SYSTEM\nUse the tools for flight data. "
                          "Report whether data is live or sample.\n"
                          "### HUMAN\n{q}")
    result = await run_with_tools(
        make_gateway(model), prompt,
        {"q": "Find flights from DEL to LIS on 2027-03-01 for 2 adults and tell me the cheapest."},
        tools, node="live_tools",
    )
    text = result.data.lower()
    require(len(result.usages) >= 2, "the model never called the flight tool")
    require("sample" in text or "demo" in text, f"answer does not say the data is demo: {result.data[:200]!r}")
    print(f"  OK  gateway tool loop ({len(result.usages)} model rounds), answer keeps the demo label")


async def check_agents(model: str) -> None:
    from datetime import date, timedelta

    from app.agents.coordinator import run_coordinator_agent
    from app.agents.critic import run_critic_agent
    from app.agents.destination import run_destination_agent
    from app.agents.discovery import run_discovery_agent
    from app.agents.itinerary import run_itinerary_agent
    from app.agents.weather import run_weather_agent
    from app.services.discovery.demo import DemoDiscoveryProvider
    from app.services.weather.demo import DemoWeatherProvider

    gateway, today = make_gateway(model), date.today()
    start = today + timedelta(days=30)
    text = (f"Two of us want to go from Delhi to Lisbon from {start} to {start + timedelta(days=3)}. "
            "Budget 3000 euros. We love food and history.")
    coordinated = await run_coordinator_agent(gateway, text, today=today)
    require(coordinated.ok and coordinated.data is not None,
            f"coordinator: {coordinated.run.status.value} {coordinated.error or coordinated.data.missing}")
    request = coordinated.data.request
    require(request.nights == 3 and request.travelers == 2 and request.currency == "EUR",
            f"coordinator extracted wrong values: nights={request.nights} travelers={request.travelers} "
            f"currency={request.currency}")

    brief = await run_destination_agent(gateway, request)
    require(brief.ok and brief.data is not None, f"destination research: {brief.run.status.value} {brief.error}")
    require(brief.data.sources == [] and brief.data.grounding == "model_knowledge_unverified",
            "destination brief must stay labelled as unverified model knowledge")

    weather = await run_weather_agent(DemoWeatherProvider(), request)
    discovery = await run_discovery_agent(DemoDiscoveryProvider(), request)
    require(weather.data is not None and discovery.data is not None, "demo providers failed")
    itinerary = await run_itinerary_agent(gateway, request, discovery.data.places, weather.data)
    require(itinerary.ok and itinerary.data is not None,
            f"itinerary: {itinerary.run.status.value} code={itinerary.run.error_code} "
            f"problems={itinerary.warnings} error={itinerary.error}")
    critic = await run_critic_agent(request, itinerary=itinerary.data, places=discovery.data, weather=weather.data,
                                    destination=brief.data)
    require(critic.data is not None, "critic produced nothing")
    errors = [i.code for i in critic.data.issues if i.severity == "error"]
    # Missing flights/hotels/budget are expected here (not part of this check); itinerary errors are not.
    unexpected = [e for e in errors if e not in ("MISSING_SECTION",)]
    require(not unexpected, f"critic found itinerary errors: {unexpected}")
    tokens = sum(r.run.tokens_in + r.run.tokens_out for r in (coordinated, brief, itinerary))
    print(f"  OK  agents: coordinator ready, destination brief unverified-labelled, itinerary valid "
          f"({len(itinerary.usages)} model call(s)), critic verdict={critic.data.verdict} ({tokens} tokens)")


async def check_workflow(model: str) -> None:
    from datetime import date, timedelta

    from langgraph.checkpoint.memory import InMemorySaver

    from app.agents.langgraph.deps import GraphDeps
    from app.agents.langgraph.graph import build_graph, run_config
    from app.llm import LLMGateway
    from app.schemas.agents import TravelPlan
    from app.services.discovery.demo import DemoDiscoveryProvider
    from app.services.flights.demo import DemoFlightProvider
    from app.services.hotels.demo import DemoHotelProvider
    from app.services.weather.demo import DemoWeatherProvider

    settings = make_live_settings(model)
    deps = GraphDeps(settings=settings, gateway=LLMGateway(settings), flights=DemoFlightProvider(),
                     hotels=DemoHotelProvider(), weather=DemoWeatherProvider(), discovery=DemoDiscoveryProvider())
    graph = build_graph(deps, InMemorySaver())
    start = date.today() + timedelta(days=30)
    text = (f"Two of us want to go from Delhi to Lisbon from {start} to {start + timedelta(days=3)}. "
            "Budget 3000 euros. We love food and history.")
    state = await graph.ainvoke({"user_text": text, "today": date.today().isoformat()}, run_config("live-check"))
    require("__interrupt__" not in state,
            f"workflow paused for input: {state['__interrupt__'][0].value if '__interrupt__' in state else ''}")
    require(state.get("plan") is not None, f"no plan produced; status={state.get('status')} "
                                           f"warnings={state.get('warnings')} stages={state.get('stages')}")
    plan = TravelPlan.model_validate(state["plan"])
    failed = {n: s for n, s in state["stages"].items() if s == "failed"}
    require(not failed, f"stages failed: {failed}; warnings={state.get('warnings')}")
    require("SAMPLE data" in plan.summary, "demo data must be labelled in the summary")
    print(f"  OK  workflow: status={plan.status}, verdict={plan.review.verdict if plan.review else None}, "
          f"revisions={state.get('revision_count', 0)}, steps={len(state['route_log'])}, "
          f"tokens={state.get('tokens_used', 0)}")


async def check_adk_destination(model: str) -> None:
    """Check 7: the optional ADK Destination Research specialist, real model, same validation as the gateway path."""
    from app.agents.adapters.factory import build_destination_specialist
    from app.agents.destination_adk import run_destination_agent_adk
    from app.schemas.agents import TravelRequest

    settings = make_live_settings(model).model_copy(update={"adk_enabled": True})
    specialist = build_destination_specialist(settings)
    require(specialist is not None, "ADK specialist was not built")
    request = TravelRequest(destination="Lisbon", origin=None, start_date=None, end_date=None, interests=["food"])
    result = await run_destination_agent_adk(specialist, request, model=model)  # type: ignore[arg-type]
    require(result.ok and result.data is not None, f"ADK destination failed: {result.run.error_code} {result.error}")
    require(result.data.sources == [], "sources must stay empty (no live search)")
    require(any("unverified" in w.lower() for w in result.warnings), "output must be labelled unverified")
    print(f"  OK  adk destination: {len(result.data.attractions)} attractions, "
          f"{result.run.tokens_in}+{result.run.tokens_out} tokens, labelled unverified")


async def main() -> int:
    load_dotenv_values()
    model = os.environ.get("OPENAI_MODEL_FAST", "").strip()
    if not os.environ.get("OPENAI_API_KEY", "").strip() or not model:
        env_file = ROOT / ".env"
        print("BLOCKED: set OPENAI_API_KEY and OPENAI_MODEL_FAST (environment or .env) to run live checks.")
        print(f"  looked for .env at: {env_file}  (exists: {env_file.exists()})")
        print(f"  OPENAI_API_KEY set: {bool(os.environ.get('OPENAI_API_KEY', '').strip())}")
        print(f"  OPENAI_MODEL_FAST set: {bool(model)}")
        print("  Values are never printed. Save .env as plain UTF-8, as '.env' (not '.env.txt') in the repo root.")
        return 2
    failures = 0
    checks = (("LangChain", check_langchain), ("ADK+LiteLLM", check_adk),
              ("Gateway structured", check_gateway_structured), ("Gateway tools", check_gateway_tools),
              ("Agents", check_agents), ("Workflow", check_workflow),
              ("ADK destination", check_adk_destination))
    for name, check in checks:
        try:
            await check(model)
        except Exception as exc:  # noqa: BLE001  deliberate: report each check's failure type, keep going
            failures += 1
            print(f"  FAIL {name}: {type(exc).__name__}: {safe(str(exc))[:600]}")
            status = getattr(exc, "status_code", None)
            if status:
                print(f"       HTTP status: {status}")
    print("RESULT:", "all live checks passed" if not failures else f"{failures} check(s) failed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

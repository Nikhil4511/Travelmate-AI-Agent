"""Live check of the OpenAI integration paths we depend on. Needs YOUR key; costs a few cents at most.

Checks, in order:
  1. LangChain ChatOpenAI with structured (Pydantic) output
  2. Google ADK agent -> LiteLLM -> OpenAI, including a function-tool round trip

Usage (from the repo root, backend venv active):
    python scripts/live_openai_check.py
Reads OPENAI_API_KEY and OPENAI_MODEL_FAST from the environment or the repo-root .env.
Exit codes: 0 all passed, 1 a check failed, 2 BLOCKED (no key/model configured).
The key is never printed.
"""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")


class CheckFailed(Exception):
    """A live check did not meet its expectation (explicit raise, so it survives `python -O`)."""


def require(condition: object, message: str) -> None:
    if not condition:
        raise CheckFailed(message)


def load_dotenv_values() -> None:
    env_file = ROOT / ".env"
    if not env_file.exists():
        return
    for line in env_file.read_text(encoding="utf-8").splitlines():
        key, sep, value = line.partition("=")
        if sep and key.strip() and not key.startswith("#") and key.strip() not in os.environ:
            os.environ[key.strip()] = value.split(" #")[0].strip()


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


async def main() -> int:
    load_dotenv_values()
    model = os.environ.get("OPENAI_MODEL_FAST", "").strip()
    if not os.environ.get("OPENAI_API_KEY", "").strip() or not model:
        print("BLOCKED: set OPENAI_API_KEY and OPENAI_MODEL_FAST (environment or .env) to run live checks.")
        return 2
    failures = 0
    for name, check in (("LangChain", check_langchain), ("ADK+LiteLLM", check_adk)):
        try:
            await check(model)
        except Exception as exc:  # noqa: BLE001  deliberate: report each check's failure type, keep going
            failures += 1
            print(f"  FAIL {name}: {type(exc).__name__}: {str(exc)[:300]}")
    print("RESULT:", "all live checks passed" if not failures else f"{failures} check(s) failed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

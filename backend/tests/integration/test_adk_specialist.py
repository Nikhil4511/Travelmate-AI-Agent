"""Phase 7: the ADK specialist adapter and the ADK-backed Destination Research agent.

A local fake server speaks the OpenAI chat-completions wire format, so the real ADK Runner -> LiteLlm -> HTTP path runs.
This proves the mechanics and our validation. It does NOT prove behaviour against the real OpenAI service: that is
check 7 of scripts/live_openai_check.py.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any

import pytest
from pydantic import SecretStr

from app.agents.adapters.adk_specialist import AdkSpecialist, parse_json_object
from app.agents.adapters.base import SpecialistAgent, SpecialistInput
from app.agents.base import AgentStatus
from app.agents.destination import UNVERIFIED
from app.agents.destination_adk import build_instruction, run_destination_agent_adk
from app.core.exceptions import LLMAuthError, LLMBudgetExceeded, LLMInvalidOutput
from app.llm import RunBudget
from app.schemas.agents import TravelRequest

pytestmark = pytest.mark.integration

BRIEF = {"overview": "A hilly coastal capital.", "attractions": ["Old town"], "hidden_gems": [],
         "best_seasons": ["Spring"], "cultural_notes": [], "alternatives": ["Porto"]}


class _Handler(BaseHTTPRequestHandler):
    requests: list[dict[str, Any]] = []
    reply: dict[str, Any] = {"status": 200, "content": json.dumps(BRIEF)}

    def log_message(self, *_: Any) -> None:
        pass

    def do_POST(self) -> None:  # noqa: N802
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        type(self).requests.append({"auth": self.headers.get("Authorization"), "body": body})
        status = type(self).reply["status"]
        if status != 200:
            payload: dict[str, Any] = {"error": {"message": "secret provider text", "code": "token_invalidated"}}
        else:
            payload = {"id": "c1", "object": "chat.completion", "created": 0, "model": body["model"],
                       "choices": [{"index": 0, "finish_reason": "stop",
                                    "message": {"role": "assistant", "content": type(self).reply["content"]}}],
                       "usage": {"prompt_tokens": 40, "completion_tokens": 25, "total_tokens": 65}}
        data = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


@pytest.fixture
def server() -> Any:
    _Handler.requests = []
    _Handler.reply = {"status": 200, "content": json.dumps(BRIEF)}
    httpd = HTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_port}/v1", _Handler
    httpd.shutdown()


def specialist(base: str) -> AdkSpecialist:
    return AdkSpecialist("destination_research", build_instruction(), model="gpt-test",
                         api_key=SecretStr("sk-fake-not-real"), api_base=base)


REQUEST = TravelRequest(destination="Lisbon", origin=None, start_date=None, end_date=None, interests=["food"])


def test_adapter_satisfies_the_protocol_and_the_instruction_has_the_schema() -> None:
    assert isinstance(specialist("http://x/v1"), SpecialistAgent)
    text = build_instruction()
    assert "JSON schema" in text and "overview" in text and "NO live sources" in text


async def test_specialist_returns_parsed_json_and_real_token_counts(server: Any) -> None:
    base, handler = server
    out = await specialist(base).run(SpecialistInput(task="Destination: Lisbon"))
    assert out.data == BRIEF and (out.tokens_in, out.tokens_out) == (40, 25)
    sent = handler.requests[0]
    assert sent["auth"] == "Bearer sk-fake-not-real" and sent["body"]["model"] == "gpt-test"
    assert sent["body"]["messages"][0]["role"] == "system" and "JSON schema" in sent["body"]["messages"][0]["content"]


async def test_each_call_uses_a_fresh_session(server: Any) -> None:
    base, handler = server
    s = specialist(base)
    await s.run(SpecialistInput(task="first"))
    await s.run(SpecialistInput(task="second"))
    second = handler.requests[1]["body"]["messages"]
    assert not any("first" in str(m.get("content")) for m in second)   # no memory between calls


async def test_destination_agent_validates_and_labels_output_as_unverified(server: Any) -> None:
    base, _ = server
    budget = RunBudget(limit=10_000)
    result = await run_destination_agent_adk(specialist(base), REQUEST, budget=budget)
    assert result.run.status is AgentStatus.OK
    assert result.data is not None and result.data.overview == BRIEF["overview"]
    assert result.data.sources == [] and UNVERIFIED in result.warnings
    assert budget.used == 65 and result.run.tokens_in == 40            # ADK tokens count against the run budget


async def test_links_in_model_output_are_rejected(server: Any) -> None:
    base, handler = server
    handler.reply = {"status": 200, "content": json.dumps({**BRIEF, "overview": "See https://evil.example now"})}
    result = await run_destination_agent_adk(specialist(base), REQUEST)
    assert result.run.status is AgentStatus.FAILED and result.run.error_code == "llm_invalid_output"
    assert "evil" not in (result.error or "")


@pytest.mark.parametrize("content", ["not json at all", "[1, 2]", json.dumps({"overview": "x"}), "x" * 25_000])
async def test_bad_model_output_is_a_typed_failure_not_a_crash(server: Any, content: str) -> None:
    base, handler = server
    handler.reply = {"status": 200, "content": content}
    result = await run_destination_agent_adk(specialist(base), REQUEST)
    assert result.run.status is AgentStatus.FAILED and result.run.error_code == "llm_invalid_output"


async def test_provider_auth_error_is_typed_and_never_leaks_provider_text(server: Any) -> None:
    base, handler = server
    handler.reply = {"status": 401, "content": ""}
    result = await run_destination_agent_adk(specialist(base), REQUEST)
    assert result.run.status is AgentStatus.FAILED and result.run.error_code == LLMAuthError.error_code
    assert "secret provider text" not in (result.error or "") and "sk-fake" not in (result.error or "")


async def test_exhausted_budget_blocks_the_call_before_any_request(server: Any) -> None:
    base, handler = server
    result = await run_destination_agent_adk(specialist(base), REQUEST, budget=RunBudget(limit=10, used=10))
    assert result.run.error_code == LLMBudgetExceeded.error_code and handler.requests == []


async def test_missing_destination_asks_the_user_instead_of_calling_the_model(server: Any) -> None:
    base, handler = server
    empty = TravelRequest(destination=None, origin=None, start_date=None, end_date=None)
    result = await run_destination_agent_adk(specialist(base), empty)
    assert result.run.status is AgentStatus.NEEDS_INPUT and handler.requests == []


def test_json_parser_accepts_fenced_json_and_rejects_everything_else() -> None:
    assert parse_json_object('```json\n{"a": 1}\n```') == {"a": 1}
    for bad in ("", "{", "null", "[]", '"s"'):
        with pytest.raises(LLMInvalidOutput):
            parse_json_object(bad)

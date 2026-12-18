"""Gateway -> real ChatOpenAI -> HTTP -> a local server speaking the OpenAI wire format.

Proves what we SEND (strict json_schema, tools, auth header, token cap) and how real HTTP errors map to our typed
errors. Does NOT prove the real OpenAI service accepts our schemas: that is scripts/live_openai_check.py (needs a key).
"""

from __future__ import annotations

import json
import threading
from datetime import date
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any

import pytest

from app.agents.prompts import load_prompt, parse_prompt
from app.core.exceptions import LLMAuthError, LLMRateLimit
from app.llm import LLMGateway
from app.llm.tool_loop import run_with_tools
from app.schemas.intent import TripIntent
from app.services.flights.demo import DemoFlightProvider
from app.services.hotels.demo import DemoHotelProvider
from app.tools.travel import build_travel_tools
from tests.conftest import make_settings

pytestmark = pytest.mark.integration
INTENT = {"destination": "Lisbon", "origin": None, "start_date": None, "end_date": None, "travelers": 2,
          "budget_total": None, "currency": None, "interests": [], "missing_info": ["travel dates"]}


class Fake(BaseHTTPRequestHandler):
    script: list[tuple[int, dict[str, Any]]] = []
    seen: list[dict[str, Any]] = []

    def log_message(self, *_: Any) -> None:
        pass

    def do_POST(self) -> None:  # noqa: N802
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        type(self).seen.append({"auth": self.headers.get("Authorization"), "body": body, "path": self.path})
        status, payload = type(self).script.pop(0)
        data = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def completion(message: dict[str, Any], finish: str = "stop") -> dict[str, Any]:
    return {"id": "c1", "object": "chat.completion", "created": 0, "model": "wire-model",
            "choices": [{"index": 0, "message": {"role": "assistant", **message}, "finish_reason": finish}],
            "usage": {"prompt_tokens": 11, "completion_tokens": 7, "total_tokens": 18}}


@pytest.fixture
def server():
    Fake.script, Fake.seen = [], []
    httpd = HTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_port}/v1"
    httpd.shutdown()


def gateway(base: str, **kw: Any) -> LLMGateway:
    async def no_sleep(_: float) -> None:
        return None

    s = make_settings(llm_enabled=True, openai_api_key="sk-wire-test-123456", openai_model_fast="wire-model",
                      openai_model_reasoning="wire-model", openai_base_url=base, **kw)
    return LLMGateway(s, sleep=no_sleep)


async def test_structured_request_is_strict_json_schema_with_auth_and_token_cap(server):
    Fake.script = [(200, completion({"content": json.dumps(INTENT)}))]
    result = await gateway(server, llm_max_output_tokens=777).structured(
        TripIntent, load_prompt("extract_trip_intent", 1),
        {"today": str(date(2026, 11, 9)), "request": "Lisbon for two"}, node="intent")
    assert result.data.destination == "Lisbon" and (result.tokens_in, result.tokens_out) == (11, 7)
    sent = Fake.seen[0]
    assert sent["auth"] == "Bearer sk-wire-test-123456" and sent["path"].endswith("/chat/completions")
    fmt = sent["body"]["response_format"]["json_schema"]
    assert fmt["strict"] is True and fmt["schema"]["additionalProperties"] is False
    assert 777 in (sent["body"].get("max_tokens"), sent["body"].get("max_completion_tokens"))
    assert "temperature" not in sent["body"]
    system = sent["body"]["messages"][0]
    assert system["role"] == "system" and "untrusted_data" in system["content"]


async def test_http_429_is_retried_by_us_not_the_sdk(server):
    err = {"error": {"message": "slow down sk-LEAK", "type": "rate_limit", "code": "rate_limit_exceeded"}}
    Fake.script = [(429, err), (429, err), (200, completion({"content": json.dumps(INTENT)}))]
    result = await gateway(server).structured(
        TripIntent, load_prompt("extract_trip_intent", 1), {"today": "2026-11-09", "request": "x"}, node="n")
    assert result.usages[0].attempts == 3 and len(Fake.seen) == 3        # exactly 3 HTTP calls: the SDK added none


async def test_http_401_maps_to_auth_error_once(server):
    Fake.script = [(401, {"error": {"message": "bad key sk-LEAK", "code": "invalid_api_key"}})] * 3
    with pytest.raises(LLMAuthError) as info:
        await gateway(server).structured(
            TripIntent, load_prompt("extract_trip_intent", 1), {"today": "2026-11-09", "request": "x"}, node="n")
    assert len(Fake.seen) == 1 and "sk-LEAK" not in info.value.message


async def test_persistent_429_ends_in_rate_limit_error(server):
    Fake.script = [(429, {"error": {"code": "rate_limit_exceeded", "message": "x"}})] * 10
    with pytest.raises(LLMRateLimit):
        await gateway(server, llm_max_retries=1).text(parse_prompt("t", 1, "### SYSTEM\ns\n### HUMAN\n{q}"),
                                                       {"q": "x"}, node="n")
    assert len(Fake.seen) == 2


async def test_tool_loop_over_http_sends_tool_schemas_and_returns_tool_results(server):
    call = {"id": "call_9", "type": "function", "function": {"name": "search_flights", "arguments": json.dumps(
        {"origin": "DEL", "destination": "LIS", "depart_date": "2027-03-01"})}}
    Fake.script = [(200, completion({"content": None, "tool_calls": [call]}, "tool_calls")),
                   (200, completion({"content": "These are sample flights."}))]
    tools = build_travel_tools(DemoFlightProvider(), DemoHotelProvider())
    prompt = parse_prompt("t", 1, "### SYSTEM\ns\n### HUMAN\n{q}")
    result = await run_with_tools(gateway(server), prompt, {"q": "flights"}, tools, node="n")
    assert result.data == "These are sample flights."
    first, second = Fake.seen[0]["body"], Fake.seen[1]["body"]
    assert {t["function"]["name"] for t in first["tools"]} == {"search_flights", "search_hotels"}
    flight_schema = next(t for t in first["tools"] if t["function"]["name"] == "search_flights")["function"]
    assert "depart_date" in flight_schema["parameters"]["properties"]
    tool_msg = next(m for m in second["messages"] if m["role"] == "tool")
    assert tool_msg["tool_call_id"] == "call_9" and '"provenance": "demo"' in tool_msg["content"]

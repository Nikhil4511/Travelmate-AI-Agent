"""Google ADK + LiteLLM + OpenAI-format integration, with NO real API key.

A local fake server speaks the OpenAI chat-completions wire format. This proves the real
ADK Runner -> LiteLlm -> OpenAI-protocol path, including a function-tool round trip.
It does NOT prove behaviour against the real OpenAI service: that is the `live` test in
scripts/live_openai_check.py, which needs the user's key and is reported BLOCKED otherwise.
"""

from __future__ import annotations

import json
import os
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any

import pytest

os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")  # no network fetch of price map

from google.adk.agents import LlmAgent  # noqa: E402
from google.adk.models.lite_llm import LiteLlm  # noqa: E402
from google.adk.runners import Runner  # noqa: E402
from google.adk.sessions import InMemorySessionService  # noqa: E402
from google.genai import types  # noqa: E402

pytestmark = pytest.mark.integration


class _FakeOpenAI(BaseHTTPRequestHandler):
    requests: list[dict[str, Any]] = []

    def log_message(self, *_: Any) -> None:  # silence
        pass

    def do_POST(self) -> None:  # noqa: N802
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        type(self).requests.append({"path": self.path, "auth": self.headers.get("Authorization"), "body": body})
        has_tool_result = any(m.get("role") == "tool" for m in body["messages"])
        if body.get("tools") and not has_tool_result:
            name = body["tools"][0]["function"]["name"]
            message: dict[str, Any] = {
                "role": "assistant", "content": None,
                "tool_calls": [{"id": "call_1", "type": "function",
                                "function": {"name": name, "arguments": json.dumps({"city": "Lisbon"})}}],
            }
            finish = "tool_calls"
        else:
            tool_text = next((m["content"] for m in body["messages"] if m.get("role") == "tool"), "no tool")
            message = {"role": "assistant", "content": f"Report based on: {tool_text}"}
            finish = "stop"
        payload = {"id": "chatcmpl-1", "object": "chat.completion", "created": 0, "model": body["model"],
                   "choices": [{"index": 0, "message": message, "finish_reason": finish}],
                   "usage": {"prompt_tokens": 5, "completion_tokens": 5, "total_tokens": 10}}
        data = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


@pytest.fixture
def fake_openai() -> Any:
    _FakeOpenAI.requests = []
    server = HTTPServer(("127.0.0.1", 0), _FakeOpenAI)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/v1", _FakeOpenAI.requests
    server.shutdown()


async def _run(agent: LlmAgent, prompt: str) -> str:
    service = InMemorySessionService()
    await service.create_session(app_name="t", user_id="u", session_id="s")
    runner = Runner(agent=agent, app_name="t", session_service=service)
    final = ""
    async for event in runner.run_async(
        user_id="u", session_id="s", new_message=types.Content(role="user", parts=[types.Part(text=prompt)])
    ):
        if event.is_final_response() and event.content and event.content.parts:
            final = "".join(p.text or "" for p in event.content.parts)
    return final


async def test_adk_agent_uses_openai_protocol_and_function_tool(fake_openai: Any) -> None:
    base, seen = fake_openai
    calls: list[str] = []

    def get_destination_facts(city: str) -> dict[str, str]:
        """Return short factual notes about a city."""
        calls.append(city)
        return {"note": f"{city} has trams"}

    agent = LlmAgent(
        name="destination_research",
        model=LiteLlm(model="openai/gpt-test", api_base=base, api_key="sk-fake-not-real"),
        instruction="Research the destination using the tool.",
        tools=[get_destination_facts],
    )
    answer = await _run(agent, "Tell me about Lisbon")

    assert calls == ["Lisbon"]                       # ADK executed our function tool
    assert "Lisbon has trams" in answer              # tool result flowed back into the model turn
    assert len(seen) == 2                            # request 1 -> tool call, request 2 -> final
    assert all(r["path"].endswith("/chat/completions") for r in seen)
    assert all(r["auth"] == "Bearer sk-fake-not-real" for r in seen)
    assert seen[0]["body"]["model"] == "gpt-test"    # "openai/" provider prefix stripped for the wire
    assert seen[0]["body"]["tools"][0]["function"]["name"] == "get_destination_facts"

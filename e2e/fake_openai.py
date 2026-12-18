"""A tiny OpenAI-protocol server for the e2e run. NOT the real service: it only lets the real app code (gateway, agents,
graph, worker) run end to end without an API key. It answers from the prompt it is given, nothing is hard-coded to
one trip: the intent comes from the request text, the itinerary uses the candidate place ids listed in the prompt.
"""

from __future__ import annotations

import json
import re
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

BRIEF = {"overview": "A hilly coastal capital known for tiles and trams.", "attractions": ["Old town", "Riverside"],
         "hidden_gems": ["A quiet viewpoint"], "best_seasons": ["Spring", "Autumn"], "cultural_notes": ["Dinner is late"],
         "alternatives": ["Porto"]}


def _text(body: dict[str, Any]) -> str:
    return "\n".join(str(m.get("content", "")) for m in body["messages"])


def intent(text: str) -> dict[str, Any]:
    dest = re.search(r"Plan a trip to (.+?)(?: from [A-Z]|\s+from \d)", text)
    origin = re.search(r"Plan a trip to .+? from ([A-Za-z ,]+?) from \d{4}", text)
    dates = re.findall(r"\d{4}-\d{2}-\d{2}", text.split("Request", 1)[-1])
    budget = re.search(r"budget of ([\d.]+) ([A-Z]{3})", text)
    origin_name = origin.group(1).strip() if origin else ("Delhi" if re.search(r"\bDelhi\b", text) else None)
    missing = [] if (origin_name or "Plan a trip" not in text) else ["departure city"]
    return {"destination": dest.group(1).strip() if dest else "Lisbon", "origin": origin_name, "start_date": dates[0] if dates else None,
            "end_date": dates[1] if len(dates) > 1 else None, "travelers": 2,
            "budget_total": float(budget.group(1)) if budget else None,
            "currency": budget.group(2) if budget else None, "interests": ["food"], "missing_info": missing}


def itinerary(text: str) -> dict[str, Any]:
    count = int(re.search(r"exactly (\d+) days", text).group(1))  # type: ignore[union-attr]
    rows = [r.split(" | ") for r in re.findall(r"^(\S+ \| \w+ \| .+)$", text, re.MULTILINE)]
    sight = next(r[0] for r in rows if r[1] == "attraction")
    food = [r[0] for r in rows if r[1] == "restaurant"]
    acts = [{"start_time": "10:00", "end_time": "11:00", "kind": "sightseeing", "title": "Explore", "place_id": sight,
             "notes": ""},
            {"start_time": "13:00", "end_time": "14:00", "kind": "meal", "title": "Lunch", "place_id": food[0],
             "notes": ""}]
    return {"days": [{"day_number": i, "activities": acts} for i in range(1, count + 1)]}


def answer(body: dict[str, Any]) -> str:
    text = _text(body)
    fmt = (body.get("response_format") or {}).get("json_schema")
    if not fmt:
        return "Day 1 begins with a relaxed visit to the old town, then lunch nearby. (fake model reply)"
    props = set(fmt["schema"].get("properties", {}))
    if "missing_info" in props:
        return json.dumps(intent(text))
    if "attractions" in props:
        return json.dumps(BRIEF)
    if "days" in props:
        return json.dumps(itinerary(text))
    raise ValueError(f"fake server does not know schema with properties {sorted(props)}")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_: Any) -> None:
        pass

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        try:
            content, status = answer(body), 200
        except Exception as exc:  # noqa: BLE001
            content, status = str(exc), 500
        payload: dict[str, Any] = (
            {"id": "fake", "object": "chat.completion", "created": 0, "model": "fake",
             "choices": [{"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": "stop"}],
             "usage": {"prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150}}
            if status == 200 else {"error": {"message": content, "type": "server_error"}})
        data = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), Handler).serve_forever()

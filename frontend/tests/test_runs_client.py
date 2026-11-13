"""Planning-run and chat client methods, and the real plan source."""

import json

import httpx
import pytest

from services.api_client import ApiClient, ApiError, ApiUnavailable
from services.plan_source import ApiPlanSource, PlanUnavailable, get_plan_source

RUN = {"id": "r1", "trip_id": "t1", "status": "queued", "questions": [], "warnings": [], "started_at": None}


def client(handler) -> ApiClient:  # type: ignore[no-untyped-def]
    return ApiClient("http://api.test", timeout=1.0, transport=httpx.MockTransport(handler), token="tok")  # noqa: S106


def test_start_run_posts_with_bearer_and_parses() -> None:
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(path=request.url.path, auth=request.headers["authorization"], method=request.method)
        return httpx.Response(202, json=RUN)

    run = client(handler).start_run("t1")
    assert seen == {"path": "/trips/t1/runs", "auth": "Bearer tok", "method": "POST"}
    assert run.active and run.status == "queued"


def test_latest_run_none_on_404_but_other_errors_raise() -> None:
    gone = {"error_code": "not_found", "message": "none", "request_id": "x"}
    assert client(lambda r: httpx.Response(404, json=gone)).latest_run("t1") is None
    with pytest.raises(ApiError):
        client(lambda r: httpx.Response(403, json={"error_code": "permission_denied", "message": "no"})
               ).latest_run("t1")


def test_conflict_surfaces_the_server_message() -> None:
    body = {"error_code": "conflict", "message": "This trip is already being planned."}
    with pytest.raises(ApiError) as err:
        client(lambda r: httpx.Response(409, json=body)).start_run("t1")
    assert err.value.status == 409 and "already being planned" in err.value.message


def test_answer_run_sends_the_answer() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert json.loads(request.content) == {"answer": "From Delhi"}
        return httpx.Response(202, json={**RUN, "status": "running"})

    assert client(handler).answer_run("r1", "From Delhi").status == "running"


def test_trip_plan_returns_plan_or_none() -> None:
    ok = client(lambda r: httpx.Response(200, json={"run_id": "r1", "plan_status": "complete", "plan": {"a": 1}}))
    assert ok.trip_plan("t1") == {"a": 1}
    missing = client(lambda r: httpx.Response(404, json={"error_code": "not_found", "message": "x"}))
    assert missing.trip_plan("t1") is None
    with pytest.raises(ApiUnavailable):
        client(lambda r: httpx.Response(200, json={"plan": "not a dict"})).trip_plan("t1")


def test_server_errors_become_unavailable() -> None:
    with pytest.raises(ApiUnavailable):
        client(lambda r: httpx.Response(500, json={})).get_run("r1")


def test_chat_roundtrip() -> None:
    turn = {"user": {"id": "1", "role": "user", "content": "hi"}, "assistant": {"id": "2", "role": "assistant",
                                                                              "content": "<b>hello</b>"}}
    c = client(lambda r: httpx.Response(200, json=turn) if r.method == "POST"
               else httpx.Response(200, json=[turn["user"], turn["assistant"]]))
    assert c.chat_send("t1", "hi").content == "<b>hello</b>"           # returned verbatim; the page renders it as text
    assert [m.role for m in c.chat_history("t1")] == ["user", "assistant"]


def test_api_plan_source() -> None:
    src = get_plan_source(False, lambda trip_id: {"x": trip_id})
    assert isinstance(src, ApiPlanSource) and not src.is_sample and src.plan_for("t9") == {"x": "t9"}
    with pytest.raises(PlanUnavailable):
        src.plan_for("")
    with pytest.raises(PlanUnavailable):
        get_plan_source(False, lambda trip_id: None).plan_for("t1")

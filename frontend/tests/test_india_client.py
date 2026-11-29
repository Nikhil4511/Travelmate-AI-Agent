import httpx

from services.api_client import ApiClient


def client(handler) -> ApiClient:
    return ApiClient("http://api", transport=httpx.MockTransport(handler))


def test_india_check_and_destinations_and_assistant_parse() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/india/check":
            return httpx.Response(200, json={"ok": False, "message": "I plan trips in India only.",
                                             "suggestions": [{"name": "Kashmir", "why": "snow"}]})
        if path == "/destinations":
            return httpx.Response(200, json=[{"slug": "goa", "name": "Goa", "state": "Goa", "start_from": "Goa",
                                              "image": None}])
        if path == "/assistant":
            return httpx.Response(200, json={"reply": "Planning", "trip_id": "t1", "run_id": "r1"})
        return httpx.Response(404, json={})

    c = client(handler)
    verdict = c.india_check("Switzerland")
    assert not verdict.ok and verdict.suggestions[0].name == "Kashmir"
    assert c.destinations()[0].slug == "goa"
    reply = c.assistant("plan a trip kanpur to goa")
    assert reply.trip_id == "t1" and reply.run_id == "r1"

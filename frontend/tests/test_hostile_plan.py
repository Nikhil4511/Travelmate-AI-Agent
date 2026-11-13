"""A plan is untrusted data (model and provider text). No page may turn it into links, images or HTML."""

import copy
import json
import re
from pathlib import Path
from typing import Any

import pytest
from streamlit.testing.v1 import AppTest

from services import plan_source

ROOT = Path(__file__).resolve().parent.parent
PLAN_PAGES = ["workspace", "explorer", "flights_hotels", "itinerary", "trip_map", "budget"]
PAYLOADS = ["![beacon](https://evil.example/p.png)", "[click me](javascript:alert(1))", "<script>alert(1)</script>",
            "<img src=x onerror=alert(1)>", "<https://evil.example/auto>", "**bold** _it_ `code` # heading"]
SAMPLE = json.loads(plan_source.SAMPLE_PATH.read_text())


def poison(value: Any, payload: str, key: str = "") -> Any:
    """Replace every free-text string (not ids, dates, enums) with the payload."""
    keep = {"id", "place_id", "provenance", "kind", "category", "currency", "verdict", "severity", "status", "code",
            "start_time", "end_time", "day", "date", "start_date", "end_date", "number", "selected_flight",
            "selected_hotel", "flight_number", "type", "area", "condition_code"}
    if isinstance(value, dict):
        return {k: poison(v, payload, k) for k, v in value.items()}
    if isinstance(value, list):
        return [poison(v, payload, key) for v in value]
    if isinstance(value, str) and key not in keep and not re.fullmatch(r"[\d.\-:T+Z ]+", value):
        return payload
    return value


@pytest.fixture(params=PAYLOADS)
def hostile(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> str:
    plan = poison(copy.deepcopy(SAMPLE), request.param)
    path = tmp_path / "hostile.json"
    path.write_text(json.dumps(plan))
    monkeypatch.setattr(plan_source, "SAMPLE_PATH", path)
    return str(request.param)


def rendered_markdown(at: AppTest) -> str:
    return "\n".join(str(m.value) for m in at.markdown) + "\n".join(str(c.value) for c in at.caption)


def rendered_html(at: AppTest) -> str:
    return "\n".join(str(h.value) for h in at.html)


@pytest.mark.parametrize("page", PLAN_PAGES)
def test_no_page_turns_plan_text_into_active_content(page: str, hostile: str) -> None:
    at = AppTest.from_file(str(ROOT / "pages" / f"{page}.py"), default_timeout=30)
    at.session_state["tm_preview"] = True
    at.run()
    assert not at.exception, [e.value for e in at.exception]

    # Markdown elements: Markdown/HTML syntax from the payload must arrive backslash-escaped.
    text = rendered_markdown(at)
    for active in ("](", "![", "<script", "<img", "<https"):
        for match in re.finditer(re.escape(active), text):
            assert text[match.start() - 1] == "\\", (page, active, text[max(0, match.start() - 60): match.start() + 60])

    # HTML elements (our templates): payload markup must be entity-escaped, never live tags or handlers.
    markup = rendered_html(at)
    assert not re.search(r"onerror\s*=", markup, re.IGNORECASE)
    assert "<img" not in markup and "<script" not in markup
    assert "https://evil.example" not in re.sub(r"&[#\w]+;", "", "".join(re.findall(r"(?:href|src)=\"[^\"]*", markup)))

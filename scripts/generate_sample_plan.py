"""Generate frontend/sample_data/sample_plan.json: a SAMPLE trip plan for the UI preview mode.

It is produced by the real workflow with the labelled DEMO providers and a scripted model answer for the two language
steps (trip intent, destination notes, itinerary text), so every flight/hotel/place/weather value carries demo provenance and the
UI shows "Sample data" badges. Nothing here is real travel data. Re-run after changing the plan schema:

    python scripts/generate_sample_plan.py
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from tests.fakes import ai  # noqa: E402
from tests.unit.test_workflow import INTENT, PLACES, make, start  # noqa: E402

OUT = ROOT / "frontend" / "sample_data" / "sample_plan.json"

BRIEF = {
    "overview": "A hilly coastal capital known for tiled streets, trams and long lunches. This text is a scripted SAMPLE, "
                "not researched travel advice.",
    "attractions": ["Old town viewpoints", "River-front promenade", "Historic tram line"],
    "hidden_gems": ["Quiet neighbourhood bakeries", "Small fado evenings"],
    "best_seasons": ["Spring", "Early autumn"],
    "cultural_notes": ["Dinner is usually late", "Tipping is modest"],
    "alternatives": ["Porto", "Seville"],
}


def activity(start_time: str, end_time: str, kind: str, title: str, place_id: str, notes: str) -> dict:
    return {"start_time": start_time, "end_time": end_time, "kind": kind, "title": title, "place_id": place_id,
            "notes": notes}


def itinerary() -> str:
    a, r, c, s = PLACES["attraction"], PLACES["restaurant"], PLACES["cafe"], PLACES["shopping"]
    days = [
        [activity("09:30", "10:15", "meal", "Slow breakfast", c[0], "Start gently after the flight."),
         activity("10:45", "12:15", "sightseeing", "First landmark", a[0], "Orientation walk."),
         activity("13:00", "14:15", "meal", "Long lunch", r[0], "Try the set menu."),
         activity("15:00", "16:30", "sightseeing", "Second landmark", a[2], "Golden-hour light later in the day.")],
        [activity("09:30", "10:15", "meal", "Coffee stop", c[1], "Local pastries."),
         activity("10:45", "12:30", "sightseeing", "Old quarter", a[1], "Wear comfortable shoes."),
         activity("13:15", "14:30", "meal", "Lunch", r[1], "Book ahead if you can."),
         activity("15:15", "16:30", "free_time", "Market browse", s[0], "Good for small gifts.")],
        [activity("09:45", "10:30", "meal", "Breakfast", c[2], "Last morning, no rush."),
         activity("11:00", "12:30", "sightseeing", "Viewpoint", a[3], "Clear-day views."),
         activity("13:15", "14:30", "meal", "Farewell lunch", r[2], "Save room for dessert.")],
    ]
    return json.dumps({"days": [{"day_number": i, "activities": d} for i, d in enumerate(days, 1)]})


async def main() -> None:
    graph, _, _ = make([ai(json.dumps({**INTENT, "interests": ["food", "history"]})), ai(json.dumps(BRIEF)),
                        ai(itinerary())])
    state = await start(graph, "sample")
    plan = state["plan"]
    assert plan["status"] == "complete", plan["status"]
    OUT.write_text(json.dumps(plan, indent=2, ensure_ascii=False, default=str) + "\n", encoding="utf-8")
    print(f"wrote {OUT.relative_to(ROOT)}: status={plan['status']}, days={len(plan['itinerary']['days'])}")


if __name__ == "__main__":
    asyncio.run(main())

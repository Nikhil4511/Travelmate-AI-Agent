"""Where a trip plan comes from.

`SamplePlanSource` serves a bundled SAMPLE plan (generated with the demo providers by
scripts/generate_sample_plan.py) for the preview mode, and every page that uses it says so.
`ApiPlanSource` is the real source (Phase 11); when a trip has no plan it says so instead of inventing one.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path
from typing import Any, Protocol

SAMPLE_PATH = Path(__file__).resolve().parent.parent / "sample_data" / "sample_plan.json"
SAMPLE_TRIP_ID = "sample"
SAMPLE_NOTICE = (
    "Preview with a sample trip. Prices, places and weather are generated with demo data and are not real. "
    "Nothing here is saved to your account."
)


class PlanUnavailable(Exception):
    """There is no plan to show (yet). The message is safe to show to the user."""


class PlanSource(Protocol):
    is_sample: bool

    def plan_for(self, trip_id: str) -> dict[str, Any]: ...


@lru_cache(maxsize=1)
def _sample() -> dict[str, Any]:
    return json.loads(SAMPLE_PATH.read_text(encoding="utf-8"))


class SamplePlanSource:
    is_sample = True

    def plan_for(self, trip_id: str) -> dict[str, Any]:
        return json.loads(json.dumps(_sample()))          # a copy: pages must not mutate the shared sample


class ApiPlanSource:
    """The real source: the latest completed plan of the signed-in user's trip, fetched through the API."""

    is_sample = False

    def __init__(self, fetch: Callable[[str], dict[str, Any] | None] | None = None) -> None:
        self._fetch = fetch

    def plan_for(self, trip_id: str) -> dict[str, Any]:
        if not trip_id:
            raise PlanUnavailable("Open one of your trips first (Saved trips), then come back here.")
        plan = self._fetch(trip_id) if self._fetch else None
        if plan is None:
            raise PlanUnavailable("This trip has not been planned yet. Start planning from the Planning page.")
        return plan


def get_plan_source(preview: bool, fetch: Callable[[str], dict[str, Any] | None] | None = None) -> PlanSource:
    return SamplePlanSource() if preview else ApiPlanSource(fetch)

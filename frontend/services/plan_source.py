"""Where a trip plan comes from.

`SamplePlanSource` serves a bundled SAMPLE plan (generated with the demo providers by
scripts/generate_sample_plan.py) for the preview mode, and every page that uses it says so.
`ApiPlanSource` is the real source: planning runs are wired to the API in the integration phase;
until then it reports that honestly instead of inventing a plan.
"""

from __future__ import annotations

import json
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
    is_sample = False

    def plan_for(self, trip_id: str) -> dict[str, Any]:
        raise PlanUnavailable("AI planning for your own trips is connected in the next release. "
                              "Use the sample trip to see how a finished plan looks.")


def get_plan_source(preview: bool) -> PlanSource:
    return SamplePlanSource() if preview else ApiPlanSource()

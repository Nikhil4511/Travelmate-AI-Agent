"""Distance and travel-time estimates. Travel times are ESTIMATES from stated assumptions, not routing results."""

from __future__ import annotations

from math import asin, cos, radians, sin, sqrt

EARTH_RADIUS_KM = 6371.0088
WALK_KMH = 4.5
TRANSIT_KMH = 18.0          # average door-to-door urban speed assumption
TRANSIT_OVERHEAD_MIN = 10   # waiting / transfers


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = radians(lat1), radians(lat2)
    a = sin((p2 - p1) / 2) ** 2 + cos(p1) * cos(p2) * sin(radians(lon2 - lon1) / 2) ** 2
    return 2 * EARTH_RADIUS_KM * asin(sqrt(a))


def estimate_travel_minutes(km: float) -> int:
    """Walk when short, otherwise urban transit. Rounded up; deliberately conservative."""
    walking = km / WALK_KMH * 60
    if walking <= 20:
        return max(1, round(walking + 0.49))
    return round(km / TRANSIT_KMH * 60 + TRANSIT_OVERHEAD_MIN + 0.49)

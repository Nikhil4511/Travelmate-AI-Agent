"""Itinerary geography in plain Python: how far each day moves a traveller, and whether the order wastes distance.

Distances are straight-line (haversine) with the same conservative travel-time assumptions as the feasibility rule
(`geo.py`); they are estimates, not routing results. Place ids and numbers only: nothing here echoes model-written text.
"""

from __future__ import annotations

from itertools import permutations

from app.agents.geo import estimate_travel_minutes, haversine_km
from app.schemas.agents import DayGeography, Issue, ItineraryDay
from app.schemas.discovery import Place

HEAVY_TRAVEL_MINUTES = 150          # warning: a lot of the day is spent moving
MAX_TRAVEL_MINUTES = 240            # error: the day cannot be enjoyed as planned
# Zigzag: warning when the route is >= 1.5x the best order AND wastes >= 3 km; error when >= 2x AND >= 10 km wasted.
ZIGZAG_RATIO, ZIGZAG_WASTED_KM = 1.5, 3.0
ZIGZAG_ERROR_RATIO, ZIGZAG_ERROR_WASTED_KM = 2.0, 10.0
EXACT_ORDER_LIMIT = 7               # brute-force the best order up to this many distinct stops (7! = 5040)


def _km(a: Place, b: Place) -> float:
    return haversine_km(a.latitude, a.longitude, b.latitude, b.longitude)


def _hops(points: list[Place]) -> list[float]:
    return [_km(a, b) for a, b in zip(points, points[1:], strict=False)]


def _path_km(points: list[Place]) -> float:
    return sum(_hops(points))


def best_order(points: list[Place]) -> tuple[list[Place], float]:
    """Shortest open path through the stops (free start and end). Exact for small days, nearest-neighbour beyond."""
    if len(points) <= 2:
        return points, _path_km(points)
    if len(points) <= EXACT_ORDER_LIMIT:
        best = min(permutations(points), key=lambda p: _path_km(list(p)))
        return list(best), _path_km(list(best))
    remaining, route = points[1:], [points[0]]
    while remaining:
        nxt = min(remaining, key=lambda p: _km(route[-1], p))
        remaining.remove(nxt)
        route.append(nxt)
    return route, _path_km(route)


def day_stops(day: ItineraryDay, by_id: dict[str, Place]) -> list[Place]:
    """The day's places in visiting order; consecutive repeats (lunch next to the museum) are one stop."""
    stops: list[Place] = []
    for act in day.activities:
        place = by_id.get(act.place_id) if act.place_id else None
        if place is not None and (not stops or stops[-1].place_id != place.place_id):
            stops.append(place)
    return stops


def analyse_day(day: ItineraryDay, by_id: dict[str, Place]) -> DayGeography:
    stops = day_stops(day, by_id)
    hops = _hops(stops)
    actual = sum(hops)
    best = best_order(stops)[1] if len(stops) > 2 else actual
    return DayGeography(
        day_number=day.day_number, stops=len(stops), route_km=round(actual, 1), best_order_km=round(best, 1),
        travel_minutes=sum(estimate_travel_minutes(h) for h in hops), longest_hop_km=round(max(hops, default=0.0), 1))


def geography_issues(days: list[ItineraryDay], by_id: dict[str, Place]) -> tuple[list[DayGeography], list[Issue]]:
    metrics: list[DayGeography] = []
    issues: list[Issue] = []
    for day in days:
        geo = analyse_day(day, by_id)
        metrics.append(geo)
        if geo.travel_minutes > MAX_TRAVEL_MINUTES:
            message = (f"about {geo.travel_minutes} min of travel between stops ({geo.route_km:.1f} km); keep a day "
                       f"under {MAX_TRAVEL_MINUTES} min by choosing places closer together")
            issues.append(Issue(severity="error", code="DAY_TRAVEL_TOO_LONG", day=day.day_number, message=message))
        elif geo.travel_minutes > HEAVY_TRAVEL_MINUTES:
            issues.append(Issue(severity="warning", code="HEAVY_TRAVEL_DAY", day=day.day_number,
                                message=f"about {geo.travel_minutes} min of travel between stops"))
        wasted = geo.route_km - geo.best_order_km
        if geo.best_order_km > 0 and geo.stops > 2 and geo.route_km >= ZIGZAG_RATIO * geo.best_order_km \
                and wasted >= ZIGZAG_WASTED_KM:
            clear = geo.route_km >= ZIGZAG_ERROR_RATIO * geo.best_order_km and wasted >= ZIGZAG_ERROR_WASTED_KM
            order = " -> ".join(p.place_id for p in best_order(day_stops(day, by_id))[0])
            message = (f"the route covers {geo.route_km:.1f} km but {geo.best_order_km:.1f} km is enough; visiting in "
                       f"the order {order} avoids backtracking")
            issues.append(Issue(severity="error" if clear else "warning", code="ZIGZAG_ROUTE", day=day.day_number,
                                message=message))
    return metrics, issues

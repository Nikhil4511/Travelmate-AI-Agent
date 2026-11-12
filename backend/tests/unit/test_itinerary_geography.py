import random
from itertools import permutations

from app.agents.itinerary_geography import _path_km, analyse_day, best_order, day_stops
from tests.unit.test_agents_critic_final import act, itinerary, mkplace


def places(offsets):
    return [mkplace(f"p{i}", 38.70 + o, -9.14 + o / 2) for i, o in enumerate(offsets)]


def test_best_order_is_the_true_shortest_open_path_for_small_days():
    rng = random.Random(7)  # noqa: S311 (seeded for a reproducible test, not security)
    for _ in range(15):
        pts = places([rng.uniform(0, 0.3) for _ in range(rng.randint(3, 6))])
        _, km = best_order(pts)
        assert abs(km - min(_path_km(list(p)) for p in permutations(pts))) < 1e-9


def test_large_days_use_a_nearest_neighbour_route_that_visits_every_stop_once():
    pts = places([0.0, 0.3, 0.05, 0.25, 0.1, 0.2, 0.15, 0.35, 0.02])
    route, km = best_order(pts)
    assert sorted(p.place_id for p in route) == sorted(p.place_id for p in pts) and km > 0


def test_consecutive_visits_to_one_place_count_as_one_stop():
    by_id = {p.place_id: p for p in places([0, 0.1])}
    day = itinerary([act("09:00", "10:00", pid="p0"), act("10:00", "11:00", "meal", "p0"),
                     act("12:00", "13:00", pid="p1")]).days[0]
    assert [p.place_id for p in day_stops(day, by_id)] == ["p0", "p1"]
    assert analyse_day(day, by_id).stops == 2


def test_notes_without_a_place_and_unknown_ids_do_not_count_and_do_not_crash():
    by_id = {p.place_id: p for p in places([0])}
    day = itinerary([act("09:00", "10:00", pid="p0"), act("11:00", "12:00", "free_time", None),
                     act("13:00", "14:00", pid="ghost")]).days[0]
    geo = analyse_day(day, by_id)
    assert geo.stops == 1 and geo.route_km == 0 and geo.travel_minutes == 0


def test_metrics_report_the_gap_between_the_planned_and_the_best_route():
    pts = places([0, 0.2, 0.01, 0.21])
    by_id = {p.place_id: p for p in pts}
    day = itinerary([act(f"{9 + 2 * i:02d}:00", f"{10 + 2 * i:02d}:00", pid=p.place_id) for i, p in enumerate(pts)]).days[0]
    geo = analyse_day(day, by_id)
    assert geo.route_km > 2 * geo.best_order_km and geo.longest_hop_km > 20

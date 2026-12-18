from datetime import date

from components import quick_plan


def test_needs_origin_destination_and_dates() -> None:
    d = date(2027, 1, 10)
    assert quick_plan.problems("Delhi", "Paris", d, date(2027, 1, 14)) == []
    assert len(quick_plan.problems("", "Paris", d, d)) == 1
    assert len(quick_plan.problems("Delhi", "", d, d)) == 1
    assert quick_plan.problems("Delhi", "Paris", d, date(2027, 1, 1))
    assert quick_plan.problems("Delhi", "Paris", None, None)

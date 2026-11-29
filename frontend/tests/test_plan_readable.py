from services import plan as P


def test_place_ids_become_names_and_info_notes_are_explained() -> None:
    plan = {"places": {"places": [{"place_id": "gm-ChIJabc", "name": "Fort Aguada"},
                                  {"place_id": "gm-ChIJdef", "name": "Baga Beach"}]}}
    review = {"verdict": "approve", "issues": [
        {"severity": "warning", "code": "ZIGZAG_ROUTE", "day": 2,
         "message": "the route covers 19.9 km but 12.8 km is enough; visiting in the order "
                    "gm-ChIJabc -> gm-ChIJdef avoids backtracking"},
        {"severity": "info", "code": "NO_BUDGET_GIVEN", "message": "no budget was given"}]}
    items = P.review_summary(review, plan)["items"]
    assert "gm-" not in items[0]["detail"] and "Fort Aguada → Baga Beach" in items[0]["detail"]
    assert items[0]["detail"].startswith("Day 2:")
    assert items[1]["meaning"].startswith("You did not set a budget") and items[1]["detail"] == ""

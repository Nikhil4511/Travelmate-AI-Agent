from services import plan as P


def test_basis_is_in_everyday_words_without_provider_names() -> None:
    assert P.plain_basis("provider price for the searched party (serpapi_google_flights, live)") == \
        "Live price found today for your travellers."
    hotel = P.plain_basis("22.00 USD x 4 nights (serpapi_google_hotels, live)")
    assert hotel.startswith("22.00 USD per night for 4 nights")
    text = P.plain_basis("Median 22.66 USD per person per day from 12 web figures x 2 x 5 days; "
                         "estimated from public web pages, not a quote")
    assert "typical price from 12 pages" in text and "2 travellers over 5 days" in text and "not a quote" in text
    margin = P.plain_basis("10% of the lines above")
    assert "serpapi" not in margin and "10%" in margin
    placeholder = P.plain_basis("PLACEHOLDER allowance 20 USD per person per day x 2 x 5 days; x")
    assert placeholder.startswith("No prices were found")


def test_review_details_are_sentences() -> None:
    assert P.plain_detail("HEAVY_TRAVEL_DAY", "about 152 min of travel between stops", {}) == \
        "You spend about 2 h 32 min travelling between stops on this day."
    far = P.plain_detail("GEO_SPREAD", "places more than 30 km from the others: A, B", {})
    assert far == "A and B are more than 30 km from the other places."
    message = "the route covers 19.9 km but 12.8 km is enough; visiting in the order X -> Y avoids backtracking"
    route = P.plain_detail("ZIGZAG_ROUTE", message, {})
    assert "19.9 km" in route and "X → Y" in route

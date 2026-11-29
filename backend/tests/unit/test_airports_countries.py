from app.services.flights.airports import resolve_airport


def test_country_maps_to_gateway() -> None:
    assert resolve_airport("France") == "CDG"
    assert resolve_airport("france, europe") == "CDG"
    assert resolve_airport("United Kingdom") == "LHR"


def test_unknown_place_is_not_guessed() -> None:
    assert resolve_airport("Atlantis") is None


def test_nearest_airports_for_a_city_without_table_entry() -> None:
    from app.services.flights.airports import nearest_airports

    # Versailles is not in the curated table: the nearest airports are the Paris ones
    codes = [c for c, _, _ in nearest_airports(48.8049, 2.1204)]
    assert "ORY" in codes or "CDG" in codes
    assert nearest_airports(-60.0, -120.0) == []   # open ocean: nothing within 250 km


def test_three_letter_place_names_are_not_mistaken_for_codes() -> None:
    assert resolve_airport("Goa") == "GOI"          # GOA is Genoa, Italy
    assert resolve_airport("goa, india") == "GOI"
    assert resolve_airport("Leh") != "LEH"           # LEH is Le Havre, France
    assert resolve_airport("DEL") == "DEL" and resolve_airport("bom") == "BOM"

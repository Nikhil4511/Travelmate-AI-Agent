from components.explore_cards import head, photo_args, search_url


def test_head_keeps_the_place_like_start_of_a_note() -> None:
    assert head("Palolem Beach - quiet and clean, good for sunsets") == "Palolem Beach"
    assert head("Basilica of Bom Jesus (UNESCO site)") == "Basilica of Bom Jesus"
    assert head("Oct to Mar: pleasant weather") == "Oct to Mar"
    assert head("") == ""


def test_photo_is_asked_for_by_place_with_the_destination_as_the_check() -> None:
    assert photo_args("place", "Goa", "Palolem Beach - quiet") == ("Palolem Beach", "Goa", "")
    assert photo_args("place", "Goa", "") == ("Goa", "Goa", "")
    assert photo_args("season", "Goa", "Monsoon (Jun-Sep): lush but rainy") == ("Goa", "Goa", "monsoon")
    assert photo_args("season", "Goa", "Oct to Mar is best") is None      # no season word: no photo


def test_read_more_is_a_duckduckgo_search_about_this_note_and_trip() -> None:
    url = search_url("place", "Goa", "Palolem Beach - quiet")
    assert url.startswith("https://duckduckgo.com/?q=Palolem+Beach+Goa+travel")
    assert "culture" in search_url("culture", "Goa", "Carnival: a street party")
    assert "best+time+to+visit+Goa" in search_url("season", "Goa", "Oct to Mar")

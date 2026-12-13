"""Hindi / English switch, the Trains tab (a link to IRCTC, no invented data) and the sign-in lockout hint."""

import re
from pathlib import Path

from streamlit.testing.v1 import AppTest

from utils import i18n
from utils.hindi import HI

ROOT = Path(__file__).resolve().parent.parent


def run(path: str, *, preview: bool = False, lang: str | None = None) -> AppTest:
    at = AppTest.from_file(str(ROOT / path), default_timeout=30)
    if preview:
        at.session_state["tm_preview"] = True
    if lang:
        at.session_state[i18n.LANG_KEY] = lang
    at.run()
    return at


def page_text(at: AppTest) -> str:
    bodies = [str(getattr(e.proto, "body", "")) for e in at.get("html")]
    return "\n".join([str(m.value) for m in at.markdown] + [str(c.value) for c in at.caption] + bodies)


def test_english_is_the_default_and_unknown_text_is_unchanged() -> None:
    state: dict = {}
    assert i18n.current(state) == "en"
    assert i18n.t("Plan your trip in India", state) == "Plan your trip in India"
    i18n.set_language("hi", state)
    assert i18n.t("Plan your trip in India", state) == HI["Plan your trip in India"]
    assert i18n.t("A sentence nobody translated", state) == "A sentence nobody translated"


def test_bad_language_code_falls_back_to_english() -> None:
    state: dict = {i18n.LANG_KEY: "xx"}
    assert i18n.current(state) == "en"
    i18n.set_language("fr", state)
    assert i18n.current(state) == "en"


def test_placeholders_are_filled_in_both_languages() -> None:
    state: dict = {}
    assert i18n.t("Hi, {name}", state, name="Nikhil") == "Hi, Nikhil"
    i18n.set_language("hi", state)
    assert "Nikhil" in i18n.t("Hi, {name}", state, name="Nikhil")


def test_every_hindi_text_keeps_its_placeholders_and_is_filled_in() -> None:
    for english, hindi in HI.items():
        assert hindi.strip(), english
        assert sorted(re.findall(r"{(\w+)}", english)) == sorted(re.findall(r"{(\w+)}", hindi)), english


def test_header_offers_hindi_by_default_and_english_when_in_hindi() -> None:
    at = run("app.py")
    assert not at.exception
    assert "Plan your trip in India" in page_text(at)
    assert [b.label for b in at.button if b.key == "tm_lang_btn"] == ["हिन्दी"]
    at = run("app.py", lang="hi")
    assert not at.exception
    assert HI["Plan your trip in India"] in page_text(at)
    assert [b.label for b in at.button if b.key == "tm_lang_btn"] == ["English"]


def test_clicking_the_switch_changes_the_language() -> None:
    # Switching back to English was checked in a real browser: AppTest drops the header after a click run.
    at = run("app.py")
    next(b for b in at.button if b.key == "tm_lang_btn").click().run()
    assert at.session_state[i18n.LANG_KEY] == "hi"
    hero = (HI["Where in India next?"], HI["Discover India, one trip at a time"])
    assert any(h in page_text(at) for h in hero)


def test_landing_form_is_in_hindi() -> None:
    at = run("pages/landing.py", lang="hi")
    assert not at.exception
    labels = [w.label for w in at.text_input] + [w.label for w in at.date_input]
    assert HI["Travelling from"] in labels and HI["Where to?"] in labels
    assert HI["Check in"] in labels


def test_trains_tab_links_to_irctc_and_invents_nothing() -> None:
    at = run("pages/flights_hotels.py", preview=True)
    assert not at.exception, [e.value for e in at.exception]
    links = at.get("link_button")
    assert [b.proto.url for b in links] == ["https://www.irctc.co.in/nget/train-search"]
    assert [b.proto.label for b in links] == ["Check seats on IRCTC"]
    body = page_text(at)
    assert "Trains between Delhi and Lisbon" in body
    assert "Train timetables, fares and seat availability change all day" in body
    trains_part = body.split("Trains between")[1].split("IRCTC is the official")[0]
    assert not re.search(r"\b\d{5}\b", trains_part)   # no invented train numbers


def test_trains_tab_in_hindi() -> None:
    at = run("pages/flights_hotels.py", preview=True, lang="hi")
    assert not at.exception, [e.value for e in at.exception]
    assert [b.proto.label for b in at.get("link_button")] == [HI["Check seats on IRCTC"]]


def test_sign_in_page_says_how_long_the_lock_lasts() -> None:
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=30)
    at.run()
    at.switch_page("pages/auth.py").run()
    assert not at.exception, [e.value for e in at.exception]
    assert any("15 minutes" in str(c.value) and "locked" in str(c.value) for c in at.caption)
    at.session_state[i18n.LANG_KEY] = "hi"
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert any("15 मिनट" in str(c.value) for c in at.caption)

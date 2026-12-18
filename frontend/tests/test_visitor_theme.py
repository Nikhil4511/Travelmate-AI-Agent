"""Themes: Indian (default) and Sky blue change only colours and fonts. Layout and features are identical."""
from __future__ import annotations

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from services.config import FrontendSettings, get_frontend_settings
from utils import theme
from utils.assets import load_css, load_india_css

ROOT = Path(__file__).resolve().parent.parent
DEFAULT = FrontendSettings.__dataclass_fields__["ui_theme"].default   # whichever theme the project starts in


def _landing(monkeypatch: pytest.MonkeyPatch, value: str | None) -> AppTest:
    if value is None:
        monkeypatch.delenv("UI_THEME", raising=False)
    else:
        monkeypatch.setenv("UI_THEME", value)
    at = AppTest.from_file(str(ROOT / "pages/landing.py"), default_timeout=30)
    at.run()
    return at


def _keys(at: AppTest) -> set[str]:
    return {str(b.key) for b in at.button}


def test_default_theme_is_one_of_the_two(monkeypatch: pytest.MonkeyPatch) -> None:
    _landing(monkeypatch, None)
    assert DEFAULT in {"india", "sky"}
    assert get_frontend_settings().ui_theme == DEFAULT


@pytest.mark.parametrize(("value", "expected"), [("india", "india"), ("sky", "sky"), ("classic", "sky"),
                                                 ("pastel", DEFAULT), ("neon", DEFAULT), ("", DEFAULT)])
def test_env_value_maps_to_a_theme(monkeypatch: pytest.MonkeyPatch, value: str, expected: str) -> None:
    _landing(monkeypatch, value)
    assert get_frontend_settings().ui_theme == expected


def test_both_themes_have_the_same_features(monkeypatch: pytest.MonkeyPatch) -> None:
    seen = []
    for value in ("india", "sky"):
        at = _landing(monkeypatch, value)
        assert not at.exception
        seen.append(_keys(at))
    assert seen[0] == seen[1]
    assert "land_guide" in seen[0]


def test_set_theme_ignores_unknown_codes() -> None:
    state: dict[str, str] = {}
    theme.set_theme("sky", state)
    assert theme.current(state) == "sky"
    theme.set_theme("bogus", state)
    assert theme.current(state) in theme.THEMES


def test_css_for_each_theme() -> None:
    india = load_india_css("india")
    assert "prefers-color-scheme: dark" in india and '[data-theme="dark"]' in india
    assert sorted(theme.THEMES) == ["india", "sky"]
    assert "fonts.googleapis" not in india
    assert ".stApp .stButton > button" in load_css()   # the calmer buttons apply to every theme


def test_no_language_switch_and_no_separate_trains_page() -> None:
    assert not (ROOT / "pages" / "trains.py").exists()
    source = (ROOT / "components" / "shell.py").read_text(encoding="utf-8")
    assert "language_button" not in source and "pages/trains.py" not in source


def test_clock_shows_no_seconds() -> None:
    source = (ROOT / "components" / "shell.py").read_text(encoding="utf-8")
    assert "second:" not in source and "hour:" in source


def test_how_to_plan_video_autoplays() -> None:
    at = AppTest.from_file(str(ROOT / "pages/guide.py"), default_timeout=30)
    at.run()
    assert not at.exception
    videos = at.get("video")
    assert videos and videos[0].proto.autoplay is True


def test_trains_is_an_option_on_flights_and_hotels() -> None:
    at = AppTest.from_file(str(ROOT / "pages/flights_hotels.py"), default_timeout=30)
    at.session_state["tm_preview"] = True
    at.run()
    assert not at.exception
    assert [tab.label for tab in at.tabs] == ["Flights", "Hotels", "Trains"]
    links = [b.proto.url for b in at.get("link_button")]
    assert links and all(u.startswith("https://www.irctc.co.in/") for u in links)


def test_trains_pill_on_home_page_links_to_irctc(monkeypatch: pytest.MonkeyPatch) -> None:
    for value in ("india", "sky"):
        monkeypatch.setenv("UI_THEME", value)
        at = AppTest.from_file(str(ROOT / "pages/landing.py"), default_timeout=30)
        at.session_state["land_mode"] = "Trains"
        at.run()
        assert not at.exception
        links = [b.proto.url for b in at.get("link_button")]
        assert links == ["https://www.irctc.co.in/nget/train-search"]


def test_header_has_no_visitor_tagline() -> None:
    source = (ROOT / "components" / "shell.py").read_text(encoding="utf-8")
    assert "Plan trips across India" not in source


def test_destination_page_with_highlight_pictures_does_not_crash(monkeypatch: pytest.MonkeyPatch) -> None:
    """Regression: a local variable named `pictures` hid the pictures module and crashed the Highlights section."""
    from components import shell
    from services.api_client import Destination, PlaceImage

    dest = Destination(slug="goa", name="Goa", state="Goa", categories=["Beaches"], tagline="Sun and sea",
                       blurb="Beaches.", best_time="Nov-Feb", highlights=["Baga Beach", "Fort Aguada"],
                       start_from="Goa")
    shots = [PlaceImage(name="Baga Beach", image_url="https://example.invalid/a.jpg",
                        page_url="https://example.invalid/a", credit="Someone")]

    class FakeClient:
        def destinations(self) -> list[Destination]:
            return [dest]

        def destination_pictures(self, slug: str) -> list[PlaceImage]:
            return shots

    monkeypatch.setattr(shell, "call", lambda action, *, quiet=False: action(FakeClient()))
    at = AppTest.from_file(str(ROOT / "pages/destination.py"), default_timeout=30)
    at.session_state["tm_destination"] = "goa"
    at.run()
    assert not at.exception
    assert any("Fort Aguada" in m.value for m in at.markdown)
    assert [b.key for b in at.button if b.key == "dest_back"] == ["dest_back"]

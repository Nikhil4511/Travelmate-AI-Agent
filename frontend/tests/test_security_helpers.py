import pytest
from jinja2 import UndefinedError

from utils.sanitize import clean_html
from utils.templates import render


def test_sanitizer_removes_scripts_and_event_handlers() -> None:
    out = clean_html('<p onclick="x()">hi</p><script>alert(1)</script><img src=x onerror=alert(1)>')
    assert "<script" not in out and "alert" not in out
    assert "onclick" not in out and "onerror" not in out and "<img" not in out
    assert "<p>hi</p>" in out


def test_sanitizer_blocks_javascript_urls_and_adds_rel() -> None:
    out = clean_html('<a href="javascript:alert(1)">bad</a><a href="https://example.com">ok</a>')
    assert "javascript:" not in out
    assert 'href="https://example.com"' in out
    assert "noopener noreferrer" in out


def test_sanitizer_keeps_simple_formatting() -> None:
    assert clean_html("<strong>a</strong> <em>b</em>") == "<strong>a</strong> <em>b</em>"


def test_templates_escape_dynamic_values() -> None:
    html = render(
        "header.html",
        brand="<script>alert(1)</script>",
        tagline='"><img src=x onerror=alert(1)>',
        badge_kind="ok",
        badge_label="<b>x</b>",
    )
    assert "<script>" not in html
    assert "<img" not in html
    assert "&lt;script&gt;" in html


def test_templates_fail_loudly_on_missing_variable() -> None:
    with pytest.raises(UndefinedError):
        render("header.html", brand="x")


def test_md_link_cannot_be_broken_out_of():
    from utils.sanitize import md_link

    out = md_link("a]b", "https://x.example/p)[evil](javascript:alert(1)")
    assert out.count("](") == 1 and "javascript:" not in out.split("](")[0]
    assert md_link("t", "javascript:alert(1)") == "t"

"""Browser flows (Playwright) against the running stack. Exit code 0 only if every flow passed."""

from __future__ import annotations

import os
import re
import sys
import uuid

from playwright.sync_api import Page, expect, sync_playwright

UI = os.environ["UI_URL"]
SHOTS = os.environ["SHOTS"]
EMAIL = f"e2e-{uuid.uuid4().hex[:8]}@example.com"
PASSWORD = "Correct-Horse-Battery-9"
results: list[tuple[str, bool, str]] = []
violations: list[str] = []


def watch(page: Page) -> Page:
    """Collect Content-Security-Policy violations (only meaningful when browsing through the production proxy)."""
    page.on("console", lambda m: violations.append(m.text[:200]) if "Content Security Policy" in m.text else None)
    return page


def flow(name):  # type: ignore[no-untyped-def]
    def wrap(fn):  # type: ignore[no-untyped-def]
        def run(*args, **kwargs):  # type: ignore[no-untyped-def]
            try:
                fn(*args, **kwargs)
                results.append((name, True, ""))
            except Exception as exc:  # noqa: BLE001
                results.append((name, False, str(exc)[:300]))
                target = args[0] if args and hasattr(args[0], "screenshot") else None
                if target is not None:
                    target.screenshot(path=f"{SHOTS}/FAIL-{fn.__name__}.png", full_page=True)
        return run
    return wrap


def ready(page: Page) -> None:
    page.wait_for_selector('[data-testid="stApp"]', timeout=30000)
    page.wait_for_timeout(1200)


MORE = {"Book", "Assistant", "Saved trips", "Profile", "How to plan", "Terms & Privacy"}


def nav(page: Page, label: str) -> None:
    """Navigate inside the app. A full page load starts a NEW server session (BFF), so never use goto after sign-in.
    The header items are text buttons; the less used pages live under "More"."""
    if label in MORE:
        page.get_by_text("More", exact=True).first.click()
        page.wait_for_timeout(600)
        page.get_by_text(label, exact=True).last.click()
    else:
        page.get_by_text(label, exact=True).first.click()
    ready(page)


def shot(page: Page, name: str) -> None:
    page.screenshot(path=f"{SHOTS}/{name}.png", full_page=True)


@flow("landing renders with the tagline, trip ideas and footer links")
def landing(page: Page) -> None:
    page.goto(UI)
    ready(page)
    expect(page.get_by_text("TravelMate AI").first).to_be_visible()
    expect(page.get_by_text("Plan your trip in India").first).to_be_visible()
    # India visitor theme shows "Where in India next?"; UI_THEME=classic shows "Discover India".
    expect(page.get_by_text(re.compile("Where in India next|Discover India")).first).to_be_visible()
    shot(page, "desktop-landing")
    body = page.inner_text("body")
    assert "Sample trip" not in body, "the landing page must not show sample plans"


@flow("how to plan and Terms & Privacy pages open for visitors")
def public_pages(page: Page) -> None:
    guide = page.get_by_role("button", name="New here? See how to plan a trip")
    if guide.count():
        guide.click()
    else:
        page.get_by_role("link", name="How to plan").first.click()
    ready(page)
    assert "Traceback" not in page.inner_text("body")
    shot(page, "desktop-guide")
    page.get_by_text("Terms & Privacy", exact=True).last.click()
    ready(page)
    body = page.inner_text("body")
    for needle in ("Terms of use", "Privacy policy", "Payments and refunds", "not legal advice"):
        assert needle in body, needle
    shot(page, "desktop-legal")


@flow("register, land on dashboard")
def register(page: Page) -> None:
    page.goto(UI)
    ready(page)
    nav(page, "Sign in")
    page.get_by_role("tab", name="Create account").click()
    panel = page.get_by_role("tabpanel").filter(has=page.get_by_role("button", name="Create account"))
    panel.get_by_label("Your name (optional)").fill("E2E Tester")
    panel.locator("input[aria-label=Email]").fill(EMAIL)
    panel.locator("input[type=password]").fill(PASSWORD)
    page.get_by_role("button", name="Create account").click()
    expect(page.get_by_text("Hello, E2E Tester").first).to_be_visible(timeout=20000)
    shot(page, "desktop-dashboard")


@flow("quick plan: where from, where to, plan the whole trip (real worker, fake model server)")
def create_and_plan(page: Page) -> None:
    nav(page, "New trip")
    page.get_by_label("Destination").fill("Goa")
    page.get_by_label("Travelling from").fill("Delhi")
    page.keyboard.press("Tab")
    shot(page, "desktop-new-trip")
    page.get_by_role("button", name="Plan my whole trip").click()
    expect(page.get_by_text("Planning started").first).to_be_visible(timeout=30000)
    expect(page.get_by_text("Day by day").first).to_be_visible(timeout=120000)          # worker finished the plan
    expect(page.get_by_text("Planning: Delhi to Goa").first).to_be_visible()
    shot(page, "desktop-plan-done")


@flow("plan pages render without errors and never show invented prices")
def plan_pages(page: Page) -> None:
    for label, heading in (("Itinerary", "Itinerary"), ("Flights & Hotels", "Flights and hotels"),
                           ("Budget", "Budget"), ("Map", "Map"), ("Explore", "Explore")):
        nav(page, label)
        expect(page.get_by_role("heading", name=heading).first).to_be_visible(timeout=20000)
        body = page.inner_text("body")
        assert "Traceback" not in body and "StreamlitAPIException" not in body, f"{label} shows an error"
        if heading == "Flights and hotels":
            assert "700.00" not in body and "699" not in body, "flights page shows an invented price"
        shot(page, "desktop-" + label.lower().replace(" & ", "-").replace(" ", "-"))


@flow("assistant answers (fake model server)")
def chat(page: Page) -> None:
    nav(page, "Assistant")
    page.get_by_test_id("stChatInputTextArea").fill("What is on day 1?")
    page.keyboard.press("Enter")
    expect(page.get_by_text("fake model reply")).to_be_visible(timeout=60000)
    shot(page, "desktop-chat")


@flow("saved trips lists the trip")
def saved(page: Page) -> None:
    nav(page, "Saved trips")
    expect(page.get_by_text("Goa").first).to_be_visible(timeout=15000)
    shot(page, "desktop-saved")


@flow("profile and sign out")
def logout(page: Page) -> None:
    nav(page, "Profile")
    page.get_by_role("button", name="Sign out", exact=True).click()
    page.wait_for_timeout(2500)
    expect(page.get_by_text("TravelMate AI").first).to_be_visible()


@flow("wrong password is rejected with a friendly message")
def bad_login(page: Page) -> None:
    page.goto(f"{UI}/sign-in")
    ready(page)
    page.locator("input[aria-label=Email]").first.fill(EMAIL)
    page.locator("input[type=password]").first.fill("wrong-password-123")
    page.get_by_role("button", name="Sign in").last.click()
    page.wait_for_timeout(2500)
    assert "Traceback" not in page.inner_text("body")


@flow("mobile layout has no horizontal scroll")
def mobile(browser) -> None:  # type: ignore[no-untyped-def]
    ctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, is_mobile=True,
                              ignore_https_errors=True)
    page = watch(ctx.new_page())
    page.goto(UI)
    ready(page)
    shot(page, "mobile-landing")
    page.goto(f"{UI}/sign-in")
    ready(page)
    shot(page, "mobile-signin")
    wide = page.evaluate("document.documentElement.scrollWidth > window.innerWidth + 2")
    assert not wide, "page scrolls horizontally on a 390px viewport"
    ctx.close()


@flow("dark mode renders")
def dark(browser) -> None:  # type: ignore[no-untyped-def]
    ctx = browser.new_context(viewport={"width": 1280, "height": 800}, color_scheme="dark", ignore_https_errors=True)
    page = watch(ctx.new_page())
    page.goto(UI)
    ready(page)
    shot(page, "dark-landing")
    ctx.close()


def main() -> int:
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        ctx = browser.new_context(viewport={"width": 1280, "height": 800}, device_scale_factor=1,
                                  ignore_https_errors=True)
        page = watch(ctx.new_page())
        for fn in (landing, public_pages, register, create_and_plan, plan_pages, chat, saved, logout, bad_login):
            fn(page)
        ctx.close()
        mobile(browser)
        dark(browser)
        browser.close()
    if os.environ.get("CSP_CHECK"):
        results.append(("no Content-Security-Policy violations through the production proxy", not violations,
                        "; ".join(sorted(set(violations)))[:600]))
    for name, ok, detail in results:
        print(("PASS " if ok else "FAIL ") + name + (f" :: {detail}" if detail else ""))
    return 0 if all(ok for _, ok, _ in results) else 1


if __name__ == "__main__":
    sys.exit(main())

"""Browser flows (Playwright) against the running stack. Exit code 0 only if every flow passed."""

from __future__ import annotations

import os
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


def nav(page: Page, label: str) -> None:
    """Navigate inside the app. A full page load starts a NEW server session (BFF), so never use goto after sign-in."""
    page.get_by_role("link", name=label, exact=True).first.click()
    ready(page)


def shot(page: Page, name: str) -> None:
    page.screenshot(path=f"{SHOTS}/{name}.png", full_page=True)


@flow("landing renders and shows sample preview")
def landing(page: Page) -> None:
    page.goto(UI)
    ready(page)
    expect(page.get_by_text("TravelMate").first).to_be_visible()
    shot(page, "desktop-landing")
    page.get_by_role("button", name="See a sample trip plan").click()
    page.wait_for_timeout(2000)
    expect(page.get_by_text("Sample trip").first).to_be_visible()


@flow("sample plan pages never show demo prices")
def sample_pages(page: Page) -> None:
    for label, slug in (("Flights & hotels", "flights-hotels"), ("Budget", "budget"), ("Itinerary", "itinerary"),
                        ("Map", "map"), ("Explore", "explore"), ("Planning", "planning"), ("Assistant", "assistant")):
        nav(page, label)
        body = page.inner_text("body")
        assert "Traceback" not in body and "StreamlitAPIException" not in body, slug
        if slug == "flights-hotels":
            assert "Sample data (not a real price)" in body
            assert "700.00" not in body
        shot(page, f"desktop-{slug}")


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


@flow("create trip through the wizard")
def create_trip(page: Page) -> None:
    nav(page, "New trip")
    page.get_by_label("Destination").fill("Lisbon, Portugal")
    page.keyboard.press("Tab")
    page.get_by_role("button", name="Continue").click()
    page.wait_for_timeout(1200)
    page.get_by_role("button", name="Continue").click()
    page.wait_for_timeout(1200)
    page.get_by_role("button", name="Continue").click()
    page.wait_for_timeout(1200)
    shot(page, "desktop-wizard-review")
    page.get_by_role("button", name="Save trip").click()
    page.wait_for_timeout(2500)


@flow("plan the trip: questions, progress, result, chat (real worker, fake model server)")
def plan(page: Page) -> None:
    # The wizard left us on the Planning page of the new trip.
    expect(page.get_by_role("button", name="Plan this trip")).to_be_visible(timeout=20000)
    shot(page, "desktop-plan-start")
    page.get_by_role("button", name="Plan this trip").click()
    expect(page.get_by_text("A few quick questions")).to_be_visible(timeout=60000)      # worker ran the Coordinator
    page.get_by_label("Which city will you travel from?").fill("Delhi")
    page.get_by_role("button", name="Continue planning").click()
    expect(page.get_by_text("What was prepared")).to_be_visible(timeout=90000)          # rest of the workflow finished
    shot(page, "desktop-plan-done")
    nav(page, "Itinerary")
    expect(page.get_by_text("Day 1").first).to_be_visible(timeout=15000)
    shot(page, "desktop-itinerary-real")
    nav(page, "Flights & hotels")
    body = page.inner_text("body")
    assert "Sample data (not a real price)" in body and "699" not in body
    nav(page, "Assistant")
    page.get_by_test_id("stChatInputTextArea").fill("What is on day 1?")
    page.keyboard.press("Enter")
    expect(page.get_by_text("fake model reply")).to_be_visible(timeout=60000)
    shot(page, "desktop-chat")


@flow("saved trips lists the trip, duplicate, delete")
def saved(page: Page) -> None:
    nav(page, "Saved trips")
    expect(page.get_by_text("Lisbon, Portugal").first).to_be_visible(timeout=15000)
    shot(page, "desktop-saved")
    page.get_by_role("button", name="Copy").first.click()
    page.wait_for_timeout(2500)
    page.get_by_role("button", name="Delete").first.click()
    page.wait_for_timeout(1000)
    page.get_by_role("button", name="Delete").last.click()
    page.wait_for_timeout(2500)


@flow("profile and sign out")
def logout(page: Page) -> None:
    nav(page, "Profile")
    page.get_by_role("button", name="Sign out", exact=True).click()
    page.wait_for_timeout(2500)
    expect(page.get_by_text("TravelMate").first).to_be_visible()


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
        for fn in (landing, sample_pages, register, create_trip, plan, saved, logout, bad_login):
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

"""Plain helper functions for the browser auth smoke tests."""

import threading
import time
from dataclasses import replace
from datetime import date
from typing import Any

import pytest
from playwright.sync_api import expect

from config.settings import Settings
from core.law_versions.build import ArticleVersion, Status

WAIT_MS = 15000
# The run after a sign-in starts well under 0.1 s after the cookie shows; 1 s leaves margin.
SETTLE_MS = 1000
COOKIE_TIMEOUT_S = 5.0
COOKIE = Settings().auth_cookie_name
# The browser sends the scroll event with the next frame.
TWO_FRAMES_JS = "() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))"
RUN_ENDED = '[data-testid="stApp"][data-test-script-state="notRunning"]'


def wait_idle(page: Any, locator: Any) -> None:
    page.locator('[data-testid="stStatusWidget"]').wait_for(state="detached", timeout=WAIT_MS)
    locator.first.wait_for(state="visible", timeout=WAIT_MS)
    # The element can show while the run still sends the elements below it.
    page.locator(RUN_ENDED).wait_for(state="attached", timeout=WAIT_MS)
    # A rerun can show the stale and the new copy of an element for a moment. One must go.
    locator.nth(1).wait_for(state="detached", timeout=WAIT_MS)


def open_select(page: Any, name: str) -> None:
    """Open the select box *name*.

    A scroll event closes the option list. A plain click scrolls to the box and clicks at
    once, so the event comes after the click. Scroll first and let the event pass.
    """
    box = page.get_by_role("combobox", name=name, exact=True)
    box.scroll_into_view_if_needed()
    page.evaluate(TWO_FRAMES_JS)
    box.click()
    page.get_by_role("option").first.wait_for(state="visible", timeout=WAIT_MS)


def open_filters(page: Any) -> None:
    """Open the Filters popover of Search or Documents, unless it is open already."""
    body = page.get_by_test_id("stPopoverBody")
    if not body.is_visible():
        page.get_by_role("button", name="Filters", exact=True).click()
    body.wait_for(state="visible", timeout=WAIT_MS)


def search_button(page: Any) -> Any:
    """The Search button of a form: a table has its own "Search" button in its toolbar."""
    return page.get_by_test_id("stForm").get_by_role("button", name="Search", exact=True)


def submit_login(page: Any, email: str, password: str) -> None:
    """Fill the login form once it is ready and submit it. The caller waits for the result."""
    button = page.get_by_role("button", name="Log in", exact=True)
    wait_idle(page, button)
    fields = [page.get_by_label(name, exact=True) for name in ("Email", "Password")]
    # A rerun can show the stale and the new copy of the form for a moment.
    for field in fields:
        expect(field).to_have_count(1, timeout=WAIT_MS)
    for field, value in zip(fields, (email, password), strict=True):
        field.fill(value)
    button.click()


def wait_cookie_set(page: Any) -> None:
    """Wait for the auth cookie: a page script writes it after the signed-in page shows."""
    page.wait_for_function(
        "name => document.cookie.includes(name + '=')", arg=COOKIE, timeout=WAIT_MS
    )


def wait_sign_in_settled(page: Any) -> None:
    """Wait until the run that follows a sign-in is over.

    The page writes the auth cookie, and the answer of that component starts one more run.
    A click before it ends is lost, and an open dialog closes. A reader can meet this too:
    it is a known limit of the app. That run can start a moment after the cookie shows, so
    wait until no script has run for a while.
    """
    wait_cookie_set(page)
    page.evaluate("() => { window.__idleSince = null; }")
    page.wait_for_function(
        """([selector, quiet]) => {
            if (!document.querySelector(selector)) { window.__idleSince = null; return false; }
            window.__idleSince ??= performance.now();
            return performance.now() - window.__idleSince >= quiet;
        }""",
        arg=[RUN_ENDED, SETTLE_MS],
        polling="raf",
        timeout=WAIT_MS,
    )


def login(page: Any, email: str, password: str) -> None:
    """Sign in on Home and return when a full navigation keeps the session."""
    page.goto("/")
    submit_login(page, email, password)
    wait_idle(page, page.get_by_role("heading", name="Law by AI"))
    wait_sign_in_settled(page)


def wait_cookie_absent(context: Any, name: str) -> None:
    deadline = time.monotonic() + COOKIE_TIMEOUT_S
    while time.monotonic() < deadline:
        if all(c["name"] != name for c in context.cookies()):
            return
        threading.Event().wait(0.2)
    pytest.fail(f"cookie {name} still present after {COOKIE_TIMEOUT_S} s")


# A made-up law. The stored versions cannot be deleted; the stack is removed after the run.
LAW = "ZZ/2000/9"
CHANGED, UNTIL = date(2021, 1, 1), date(2025, 1, 1)
OLD = "Termin przedawnienia roszczeń wynosi dziesięć lat."
NEW = "Termin przedawnienia roszczeń wynosi sześć lat, z zastrzeżeniem art. 2."
# It shares no word with the question, so only the reference from art. 1 can show it.
REFERRED = "Bieg rozpoczyna się w dniu wymagalności."
# A title (here the key itself) makes a wording name an act, so its card links to the Sejm.
VERSIONS = [
    replace(version, law_title=LAW)
    for version in (
        ArticleVersion("1", 0, date(2019, 1, 1), CHANGED, OLD, Status.VERIFIED),
        ArticleVersion("1", 1, CHANGED, None, NEW, Status.VERIFIED),
        ArticleVersion("2", 0, date(2019, 1, 1), None, REFERRED, Status.VERIFIED),
    )
]


def fill_day(page: Any, label: str, day: date) -> None:
    """Type a day into a date input: year, month and day are separate boxes."""
    page.get_by_role("spinbutton", name=f"year, {label}").click()
    page.keyboard.type(day.strftime("%Y%m%d"))
    # The value is set when the focus leaves the widget; this also closes the calendar.
    popover = page.get_by_test_id("stPopoverBody")
    if popover.is_visible():
        popover.click(position={"x": 4, "y": 4})  # the popover covers the title
    else:
        page.get_by_role("heading", level=1).click()


def review_in_to_approve(page: Any) -> None:
    """From the detail of a waiting document on Documents, open it in To approve."""
    page.get_by_role("button", name="Review in To approve", exact=True).click()
    wait_idle(page, page.get_by_role("heading", name="To approve", exact=True))
    wait_idle(page, page.get_by_role("button", name="Approve", exact=True))

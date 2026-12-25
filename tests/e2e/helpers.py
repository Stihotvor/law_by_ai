"""Plain helper functions for the browser auth smoke tests."""

import threading
import time
from typing import Any

import pytest

from config.settings import Settings

WAIT_MS = 15000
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


def submit_login(page: Any, email: str, password: str) -> None:
    """Fill the login form once it is ready and submit it. The caller waits for the result."""
    button = page.get_by_role("button", name="Log in", exact=True)
    wait_idle(page, button)
    page.get_by_label("Email", exact=True).fill(email)
    page.get_by_label("Password", exact=True).fill(password)
    button.click()


def wait_cookie_set(page: Any) -> None:
    """Wait for the auth cookie: a page script writes it after the signed-in page shows."""
    page.wait_for_function(
        "name => document.cookie.includes(name + '=')", arg=COOKIE, timeout=WAIT_MS
    )


def login(page: Any, email: str, password: str) -> None:
    """Sign in on Home and return when a full navigation keeps the session."""
    page.goto("/")
    submit_login(page, email, password)
    wait_idle(page, page.get_by_role("heading", name="Law by AI"))
    wait_cookie_set(page)


def wait_cookie_absent(context: Any, name: str) -> None:
    deadline = time.monotonic() + COOKIE_TIMEOUT_S
    while time.monotonic() < deadline:
        if all(c["name"] != name for c in context.cookies()):
            return
        threading.Event().wait(0.2)
    pytest.fail(f"cookie {name} still present after {COOKIE_TIMEOUT_S} s")

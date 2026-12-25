"""Plain helper functions for the browser auth smoke tests."""

import threading
import time
from typing import Any

import pytest

WAIT_MS = 15000
COOKIE_TIMEOUT_S = 5.0
RUN_ENDED = '[data-testid="stApp"][data-test-script-state="notRunning"]'


def wait_idle(page: Any, locator: Any) -> None:
    page.locator('[data-testid="stStatusWidget"]').wait_for(state="detached", timeout=WAIT_MS)
    locator.first.wait_for(state="visible", timeout=WAIT_MS)
    # The element can show while the run still sends the elements below it.
    page.locator(RUN_ENDED).wait_for(state="attached", timeout=WAIT_MS)
    # A rerun can show the stale and the new copy of an element for a moment. One must go.
    locator.nth(1).wait_for(state="detached", timeout=WAIT_MS)


def login(page: Any, email: str, password: str) -> None:
    page.goto("/")
    page.get_by_label("Email", exact=True).fill(email)
    page.get_by_label("Password", exact=True).fill(password)
    page.get_by_role("button", name="Log in", exact=True).click()
    wait_idle(page, page.get_by_role("heading", name="Law by AI"))


def wait_cookie_absent(context: Any, name: str) -> None:
    deadline = time.monotonic() + COOKIE_TIMEOUT_S
    while time.monotonic() < deadline:
        if all(c["name"] != name for c in context.cookies()):
            return
        threading.Event().wait(0.2)
    pytest.fail(f"cookie {name} still present after {COOKIE_TIMEOUT_S} s")

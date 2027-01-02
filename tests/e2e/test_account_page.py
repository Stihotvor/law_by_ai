"""Browser test of the Account page: a password change ends the other session."""

from collections.abc import Callable
from typing import Any

import pytest
from playwright.sync_api import expect

from .helpers import COOKIE, WAIT_MS, login, submit_login, wait_idle

pytestmark = pytest.mark.e2e

MakeUser = Callable[[str], tuple[str, str]]
NEW = "a-brand-new-password-9"
DONE = "Password changed. Your other sessions are signed out."


def _cookie(context: Any) -> str:
    return next((c["value"] for c in context.cookies() if c["name"] == COOKIE), "")


def _change(page: Any, current: str) -> None:
    page.get_by_label("Current password", exact=True).fill(current)
    page.get_by_label("New password", exact=True).fill(NEW)
    page.get_by_label("Repeat the new password", exact=True).fill(NEW)
    page.get_by_role("button", name="Change password").click()


def test_change_password(
    page: Any,
    context: Any,
    browser: Any,
    browser_context_args: dict[str, Any],
    fail_on_unexpected_404: Callable[[Any], None],
    make_user: MakeUser,
) -> None:
    email, password = make_user("user")
    other_context = browser.new_context(**browser_context_args)
    try:
        other = other_context.new_page()
        fail_on_unexpected_404(other)
        login(other, email, password)
        login(page, email, password)
        page.goto("/account")
        wait_idle(page, page.get_by_role("button", name="Change password"))

        _change(page, "not-the-password-0")
        wait_idle(page, page.get_by_text("Your current password is wrong."))
        # The typed text stays after an error.
        expect(page.get_by_label("New password", exact=True)).to_have_value(NEW)
        old_cookie = _cookie(context)
        _change(page, password)
        wait_idle(page, page.get_by_text(DONE))
        expect(page.get_by_label("Current password", exact=True)).to_have_value("")
        page.wait_for_function(
            "([name, old]) => !document.cookie.includes(name + '=' + old)",
            arg=[COOKIE, old_cookie],
            timeout=WAIT_MS,
        )

        # This session survives a reload; the other one is asked to sign in again.
        page.reload()
        wait_idle(page, page.get_by_role("heading", name="Account", exact=True))
        other.reload()
        wait_idle(other, other.get_by_role("button", name="Log in", exact=True))
        submit_login(other, email, password)
        wait_idle(other, other.get_by_text("Invalid email or password."))
        submit_login(other, email, NEW)
        wait_idle(other, other.get_by_role("button", name="Log out"))
    finally:
        other_context.close()

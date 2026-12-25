"""Browser check of the Changes page against the Docker stack."""

from collections.abc import Callable
from typing import Any

import pytest
from playwright.sync_api import expect

from config.settings import Settings

from .helpers import WAIT_MS, login, wait_idle

pytestmark = pytest.mark.e2e

COOKIE = Settings().auth_cookie_name


def test_user_opens_a_change_and_sees_the_diff(
    page: Any, make_user: Callable[[str], tuple[str, str]], changed_document: str
) -> None:
    email, password = make_user("user")
    login(page, email, password)
    page.wait_for_function("name => document.cookie.includes(name + '=')", arg=COOKIE)
    page.goto("/changes")
    wait_idle(page, page.get_by_role("heading", name="Changes"))
    expect(page.get_by_text(changed_document, exact=True)).to_have_count(2, timeout=WAIT_MS)
    expect(page.get_by_text("Updated", exact=True).first).to_be_visible()
    expect(page.get_by_text("New", exact=True).first).to_be_visible()

    page.get_by_role("button", name="Open", exact=True).first.click()

    expect(page.get_by_text("-Old line.")).to_be_visible(timeout=WAIT_MS)
    expect(page.get_by_text("+New line.")).to_be_visible()
    expect(page.get_by_text("Version 1 |")).to_be_visible()

    page.get_by_role("button", name="Back to the list", exact=True).click()
    expect(page.get_by_role("button", name="Open", exact=True).first).to_be_visible(timeout=WAIT_MS)

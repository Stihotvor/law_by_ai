"""Browser check of the Changes page against the Docker stack."""

from collections.abc import Callable
from typing import Any

import pytest
from playwright.sync_api import expect

from config.settings import Settings

from .helpers import LAW, WAIT_MS, login, wait_idle

pytestmark = pytest.mark.e2e

COOKIE = Settings().auth_cookie_name


def test_user_opens_a_change_and_sees_the_diff(
    page: Any, make_user: Callable[[str], tuple[str, str]], approved_change: str
) -> None:
    email, password = make_user("user")
    login(page, email, password)
    page.wait_for_function("name => document.cookie.includes(name + '=')", arg=COOKIE)
    page.goto("/changes")
    wait_idle(page, page.get_by_role("heading", name="Changes"))
    expect(page.get_by_text(approved_change, exact=True)).to_have_count(2, timeout=WAIT_MS)
    expect(page.get_by_text("Updated", exact=True).first).to_be_visible()
    expect(page.get_by_text("New", exact=True).first).to_be_visible()
    for label in ("Source", "Area"):
        expect(page.get_by_role("combobox", name=label)).to_be_visible()

    # The arrow of each filter box is a button named "Open" too.
    open_buttons = page.get_by_test_id("stButton").get_by_role("button", name="Open", exact=True)
    open_buttons.first.click()

    marked = page.locator(".lbai-diff")
    expect(marked.locator("del")).to_have_text("Old", timeout=WAIT_MS)
    expect(marked.locator("ins")).to_have_text("New")
    page.get_by_text("Side by side", exact=True).click()
    expect(marked.locator(".head")).to_contain_text("Version 2", timeout=WAIT_MS)
    expect(page.get_by_text("Version 1 |")).to_be_visible()

    page.get_by_role("button", name="Go back to list", exact=True).click()
    expect(open_buttons.first).to_be_visible(timeout=WAIT_MS)


def test_user_compares_a_law_between_two_days(
    page: Any, make_user: Callable[[str], tuple[str, str]], dated_law: None
) -> None:
    login(page, *make_user("user"))
    page.wait_for_function("name => document.cookie.includes(name + '=')", arg=COOKIE)
    page.goto("/changes")
    wait_idle(page, page.get_by_role("heading", name="Changes"))
    page.get_by_role("tab", name="Law between two dates").click()
    page.get_by_role("combobox").filter(visible=True).first.click()
    page.get_by_role("option", name=LAW).click()
    for label, day in (("From date", "20200601"), ("To date", "20220601")):
        # The date box has one field per part; typing moves on to the next one.
        page.get_by_role("spinbutton", name=f"year, {label}").click()
        page.keyboard.type(day)
        page.keyboard.press("Tab")
    page.get_by_role("button", name="Compare", exact=True).click()

    page.get_by_role("button", name="Art. 1", exact=True).click(timeout=WAIT_MS)

    window = page.get_by_role("dialog")
    marked = window.locator(".lbai-diff")
    expect(marked.locator("del").first).to_be_visible(timeout=WAIT_MS)
    expect(marked.locator("ins").first).to_be_visible()

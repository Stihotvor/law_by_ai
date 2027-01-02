"""Browser check of the Search page against the Docker stack (fake embedding server)."""

import re
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from playwright.sync_api import expect

from config.settings import Settings
from core.notices import NOT_LEGAL_ADVICE_NOTICE

from .helpers import WAIT_MS, fill_day, login, open_filters, wait_idle

pytestmark = [pytest.mark.e2e, pytest.mark.usefixtures("searchable_documents")]

COOKIE = Settings().auth_cookie_name
PARTIAL = "One part of the search is not available now."


def _open(page: Any, make_user: Callable[[str], tuple[str, str]]) -> None:
    login(page, *make_user("user"))
    page.wait_for_function("name => document.cookie.includes(name + '=')", arg=COOKIE)
    page.goto("/search")
    wait_idle(page, page.get_by_role("heading", name="Search", exact=True))


def _search(page: Any, text: str) -> None:
    page.get_by_role("textbox", name="Search", exact=True).fill(text)
    page.get_by_role("button", name="Search", exact=True).click()


def test_user_searches_and_narrows_by_area(
    page: Any, make_user: Callable[[str], tuple[str, str]]
) -> None:
    _open(page, make_user)
    _search(page, "dzieci")

    family = page.get_by_text("E2E alimony act", exact=True)
    taxes = page.get_by_text("E2E tax act", exact=True)
    expect(family).to_be_visible(timeout=WAIT_MS)
    expect(taxes).to_be_visible(timeout=WAIT_MS)
    expect(page.get_by_text("E2E draft act")).to_have_count(0)
    expect(page.get_by_text(PARTIAL)).to_have_count(0)
    link = page.get_by_role("link", name="Source", exact=True).first
    expect(link).to_have_attribute("href", re.compile(r"^https://example\.org/e2e-search-"))

    expect(page.get_by_text("Alimenty na dziecko ustala sąd rodzinny.")).to_be_visible()
    expect(page.get_by_text(re.compile(r"^Confidence: (0\.\d\d|1\.00)$"))).to_have_count(2)
    expect(page.get_by_text(NOT_LEGAL_ADVICE_NOTICE, exact=True)).to_be_visible()

    open_filters(page)
    area = page.get_by_test_id("stSelectbox").filter(has_text="Area of law")
    area.get_by_role("combobox").click()
    page.get_by_role("option", name="Taxes (1)", exact=True).click()
    expect(family).to_have_count(0, timeout=WAIT_MS)
    expect(taxes).to_be_visible(timeout=WAIT_MS)


def test_user_narrows_by_date_together_with_the_area(
    page: Any, make_user: Callable[[str], tuple[str, str]]
) -> None:
    _open(page, make_user)
    _search(page, "dzieci")
    family = page.get_by_text("E2E alimony act", exact=True)
    taxes = page.get_by_text("E2E tax act", exact=True)
    expect(taxes).to_be_visible(timeout=WAIT_MS)
    today = datetime.now(UTC).date()

    open_filters(page)
    fill_day(page, "Updated here from", today + timedelta(days=1))
    expect(page.get_by_text("No results.", exact=True)).to_be_visible(timeout=WAIT_MS)
    open_filters(page)
    fill_day(page, "Updated here from", today - timedelta(days=1))
    expect(taxes).to_be_visible(timeout=WAIT_MS)
    expect(family).to_be_visible()
    open_filters(page)
    area = page.get_by_test_id("stSelectbox").filter(has_text="Area of law")
    area.get_by_role("combobox").click()
    page.get_by_role("option", name="Taxes (1)", exact=True).click()
    expect(family).to_have_count(0, timeout=WAIT_MS)
    expect(taxes).to_be_visible()


def test_wrong_dates_are_said_while_the_filters_are_closed(
    page: Any, make_user: Callable[[str], tuple[str, str]]
) -> None:
    _open(page, make_user)
    today = datetime.now(UTC).date()
    open_filters(page)
    fill_day(page, "Updated here from", today)
    open_filters(page)
    fill_day(page, "Updated here to", today - timedelta(days=1))
    page.mouse.click(5, 5)  # outside the popover: it closes
    expect(page.get_by_test_id("stPopoverBody")).to_be_hidden(timeout=WAIT_MS)

    message = page.get_by_text("The first date must not be after the last date.")
    expect(message.filter(visible=True)).to_have_count(1, timeout=WAIT_MS)


def test_local_version_opens_the_document(
    page: Any, make_user: Callable[[str], tuple[str, str]]
) -> None:
    _open(page, make_user)
    _search(page, "alimenty")
    page.get_by_role("button", name="Local version", exact=True).click()
    back = page.get_by_role("button", name="Show all documents", exact=True)
    expect(back).to_be_visible(timeout=WAIT_MS)
    expect(page.get_by_text("E2E alimony act", exact=True)).to_be_visible()
    back.click()
    expect(back).to_have_count(0, timeout=WAIT_MS)


def test_each_of_several_searches_counts(
    page: Any, make_user: Callable[[str], tuple[str, str]]
) -> None:
    """The second search in a row was lost: the box went back to the text before it."""
    _open(page, make_user)
    box = page.get_by_role("textbox", name="Search", exact=True)
    family = page.get_by_text("E2E alimony act", exact=True)
    taxes = page.get_by_text("E2E tax act", exact=True)

    _search(page, "alimenty")
    expect(family).to_be_visible(timeout=WAIT_MS)
    expect(taxes).to_have_count(0)
    _search(page, "ulga")
    expect(taxes).to_be_visible(timeout=WAIT_MS)
    expect(family).to_have_count(0)
    expect(box).to_have_value("ulga")

    box.fill("alimenty")
    box.press("Enter")
    expect(family).to_be_visible(timeout=WAIT_MS)
    expect(taxes).to_have_count(0)
    box.fill("helikopter")
    box.press("Enter")
    expect(page.get_by_text("No results.", exact=True)).to_be_visible(timeout=WAIT_MS)
    expect(box).to_have_value("helikopter")


def test_zero_hits_show_no_results(
    page: Any, make_user: Callable[[str], tuple[str, str]], dated_law: None
) -> None:
    _open(page, make_user)
    _search(page, "helikopter")
    expect(page.get_by_text("No results.", exact=True)).to_be_visible(timeout=WAIT_MS)
    main = page.get_by_test_id("stMain")
    expect(main.get_by_role("link", name="Law on a date")).to_be_visible()
    # No box at all: the notice is a grey line, and nothing needs care.
    expect(page.get_by_test_id("stAlert")).to_have_count(0)
    expect(page.get_by_text(NOT_LEGAL_ADVICE_NOTICE, exact=True)).to_be_visible()


def test_a_visitor_sees_the_login_form(page: Any) -> None:
    page.goto("/search")
    expect(page.get_by_label("Password", exact=True)).to_be_visible(timeout=WAIT_MS)
    expect(page.get_by_role("textbox", name="Search", exact=True)).to_have_count(0)

"""Browser check of the "Law on a date" page against the Docker stack (fake embedding server)."""

import re
from collections.abc import Callable
from typing import Any

import pytest
from playwright.sync_api import expect

from core.notices import NOT_LEGAL_ADVICE_NOTICE

from .helpers import (
    LAW,
    NEW,
    OLD,
    REFERRED,
    UNTIL,
    WAIT_MS,
    login,
    open_select,
    submit_login,
    wait_idle,
    wait_sign_in_settled,
)

pytestmark = pytest.mark.e2e


def _ask(page: Any, on: str) -> None:
    """Ask on the day *on*, given as eight digits: year, month, day."""
    page.get_by_role("textbox", name="Question", exact=True).fill("termin przedawnienia roszczeń")
    # The date box has one field per part; typing moves on to the next one.
    page.get_by_role("spinbutton", name="year, Date of the case").click()
    page.keyboard.type(on)
    page.keyboard.press("Tab")
    page.get_by_role("button", name="Find law", exact=True).click()


def test_buttons_are_44px_high_and_rare_ones_are_blue_links(
    page: Any, make_user: Callable[[str], tuple[str, str]], dated_law: None
) -> None:
    page.emulate_media(color_scheme="light")
    login(page, *make_user("user"))
    page.goto("/law")
    wait_idle(page, page.get_by_role("heading", name="Law on a date", exact=True))
    _ask(page, "20220601")
    download = page.get_by_role("button", name="Download as Markdown", exact=True)
    expect(download).to_be_visible(timeout=WAIT_MS)
    expect(download).to_have_css("color", "rgb(11, 92, 173)")
    download.hover()
    expect(download).to_have_css("color", "rgb(11, 92, 173)")
    main_button = page.get_by_role("button", name="Find law", exact=True)
    expect(main_button).to_have_css("background-color", "rgb(11, 92, 173)")
    for button in (download, main_button):
        box = button.bounding_box()
        assert box is not None
        assert box["height"] >= 44


def test_an_article_card_has_two_buttons_and_blue_links(
    page: Any, make_user: Callable[[str], tuple[str, str]], dated_law: None
) -> None:
    page.emulate_media(color_scheme="light")
    email, password = make_user("user")
    page.goto(f"/law?law={LAW}&article=1&date=2020-06-01")
    submit_login(page, email, password)
    expect(page.get_by_text(OLD, exact=True)).to_be_visible(timeout=WAIT_MS)
    wait_sign_in_settled(page)

    history = page.get_by_role("button", name="Show history", exact=True)
    copy = page.get_by_role("button", name="Copy address", exact=True)
    official, new_tab, pdf = (
        page.get_by_role("link", name=name, exact=True)
        for name in ("Open official text (Sejm)", "Open in new tab", "Open PDF")
    )
    for link in (new_tab, copy, pdf):
        expect(link).to_have_css("color", "rgb(11, 92, 173)")
    for button in (history, official):
        expect(button).not_to_have_css("color", "rgb(11, 92, 173)")
    for control in (history, official, new_tab, copy, pdf):
        box = control.bounding_box()
        assert box is not None
        assert box["height"] >= 44

    # The new tab shows the same article on the same day, for the signed-in reader.
    with page.context.expect_page() as opened:
        new_tab.click()
    tab = opened.value
    expect(tab.get_by_text(OLD, exact=True)).to_be_visible(timeout=WAIT_MS)
    expect(tab.get_by_text("The law as it read on 2020-06-01.", exact=True)).to_be_visible()


def test_the_date_picks_the_wording_and_its_references(
    page: Any, make_user: Callable[[str], tuple[str, str]], dated_law: None
) -> None:
    login(page, *make_user("user"))
    state = f"{LAW}: amendments included up to {UNTIL}; ready to search"
    expect(page.get_by_text(state, exact=True)).to_be_visible(timeout=WAIT_MS)
    page.goto("/law")
    wait_idle(page, page.get_by_role("heading", name="Law on a date", exact=True))
    expect(page.get_by_text(NOT_LEGAL_ADVICE_NOTICE)).to_be_visible(timeout=WAIT_MS)
    old, new, referred = (page.get_by_text(t, exact=True) for t in (OLD, NEW, REFERRED))
    link = page.get_by_text(f"Referred to by Art. 1, {LAW}", exact=True)

    _ask(page, "20200601")
    expect(old).to_be_visible(timeout=WAIT_MS)
    expect(new).to_have_count(0)
    expect(referred).to_have_count(0)

    _ask(page, "20220601")
    expect(new).to_be_visible(timeout=WAIT_MS)
    expect(old).to_have_count(0)
    expect(referred).to_be_visible(timeout=WAIT_MS)
    expect(link).to_be_visible()

    expect(page.get_by_role("button", name="Local version")).to_have_count(0)
    page.get_by_role("button", name="Show history").first.click()
    window = page.get_by_role("dialog")
    marked = window.locator(".lbai-diff")
    expect(marked.locator("del").first).to_be_visible(timeout=WAIT_MS)
    expect(marked.locator("ins").first).to_be_visible()
    # The switch keeps the window open and puts the two wordings in columns.
    window.get_by_text("Side by side", exact=True).click()
    expect(marked.locator(".head")).to_contain_text("Before", timeout=WAIT_MS)
    # The older wording is chosen from the list and has nothing to compare with.
    window.get_by_test_id("stRadio").locator("label").last.click()
    expect(marked).to_have_count(0, timeout=WAIT_MS)
    expect(window.get_by_text(OLD, exact=True)).to_be_visible()


def test_a_link_opens_the_article_after_sign_in(
    page: Any, make_user: Callable[[str], tuple[str, str]], dated_law: None
) -> None:
    email, password = make_user("user")
    page.goto(f"/law?law={LAW}&article=1&date=2020-06-01")
    submit_login(page, email, password)
    expect(page.get_by_text(OLD, exact=True)).to_be_visible(timeout=WAIT_MS)
    expect(page.get_by_text(NEW, exact=True)).to_have_count(0)
    wait_sign_in_settled(page)

    page.get_by_role("button", name="Copy address", exact=True).click()
    address = page.get_by_role("dialog").locator("code")
    expect(address).to_contain_text("/law?law=ZZ%2F", timeout=WAIT_MS)
    assert "article=1&date=2020-06-01" in address.inner_text()


def test_an_article_is_read_from_the_contents(
    page: Any, make_user: Callable[[str], tuple[str, str]], dated_law: None
) -> None:
    email, password = make_user("user")
    # From a linked article: a choice removes it, and the reader must stay on the second tab.
    page.goto(f"/law?law={LAW}&article=2&date=2020-06-01")
    submit_login(page, email, password)
    expect(page.get_by_text(REFERRED, exact=True)).to_be_visible(timeout=WAIT_MS)
    wait_sign_in_settled(page)
    tab = page.get_by_role("tab", name="Read a law", exact=True)
    tab.click()
    wait_idle(page, tab)  # the choice of a tab reruns the page, which closes an open list
    open_select(page, "Law")
    page.get_by_role("option", name=LAW, exact=True).click()
    expect(page.get_by_text(REFERRED, exact=True)).to_have_count(0, timeout=WAIT_MS)
    page.get_by_role("spinbutton", name="year, Date to read the law on").click()
    page.keyboard.type("20200601")
    # Outside a form the date is taken when the reader leaves the box.
    page.get_by_text("Only these laws are loaded", exact=False).click()
    expect(page.get_by_role("combobox", name="Article", exact=True)).to_be_visible(timeout=WAIT_MS)
    wait_idle(page, tab)
    open_select(page, "Article")
    page.get_by_role("option", name="Art. 1", exact=True).click()

    expect(page.get_by_text(OLD, exact=True)).to_be_visible(timeout=WAIT_MS)
    expect(tab).to_have_attribute("aria-selected", "true")
    page.get_by_role("button", name="Show history", exact=True).click()
    added = page.get_by_role("dialog").locator(".lbai-diff ins")
    expect(added.first).to_be_visible(timeout=WAIT_MS)


def test_an_admin_sees_the_wordings_to_review(
    page: Any, make_user: Callable[[str], tuple[str, str]], dated_law: None
) -> None:
    login(page, *make_user("admin"))
    page.goto("/to-approve")
    wait_idle(page, page.get_by_role("heading", name="To approve", exact=True))
    page.get_by_role("button", name=re.compile(r"^Law wordings")).click()
    expect(page.get_by_text("These wordings are not certain", exact=False)).to_be_visible(
        timeout=WAIT_MS
    )

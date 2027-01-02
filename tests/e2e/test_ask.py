"""Browser check of the Ask page against the Docker stack (no model, no worker)."""

import re
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from playwright.sync_api import expect

from config.settings import Settings
from core.notices import NOT_LEGAL_ADVICE_NOTICE
from core.procedures.parse import parse_procedure_yaml
from plugins.relational_db.postgres import PostgreSQLStore

from .helpers import WAIT_MS, login, wait_idle

pytestmark = pytest.mark.e2e

# Same text as T1 SEED_QUESTIONS["pesel"]: a clear match that never needs the model.
SEED_QUESTION = "How do I get a PESEL as a non-EU citizen?"
COOKIE = Settings().auth_cookie_name
ERASED = "Your stored questions, answers and ticked steps are erased."
UNAVAILABLE = "The assistant is not available. Try again later."


def _open_ask(page: Any) -> None:
    # The cookie is written by the page script: a full navigation needs it set first.
    page.wait_for_function("name => document.cookie.includes(name + '=')", arg=COOKIE)
    page.goto("/ask")
    wait_idle(page, page.get_by_role("heading", name="What do you need to know?"))


def test_user_asks_seed_question_and_sees_cited_checklist(
    page: Any, make_user: Callable[[str], tuple[str, str]]
) -> None:
    email, password = make_user("user")
    login(page, email, password)
    _open_ask(page)
    # The notice is on the page before the first question (a new user has no history).
    notice = page.get_by_text(NOT_LEGAL_ADVICE_NOTICE, exact=True)
    expect(page.get_by_text("No answers yet.", exact=True)).to_be_visible(timeout=WAIT_MS)
    expect(notice).to_have_count(1)
    expect(notice).to_be_visible()

    page.get_by_label("Question", exact=True).fill(SEED_QUESTION)
    page.get_by_role("button", name="Find an answer", exact=True).click()

    source = page.get_by_role("link", name="Source", exact=True).first
    expect(source).to_be_visible(timeout=WAIT_MS)
    expect(source).to_have_attribute("href", re.compile(r"^https://"))
    expect(page.get_by_text("Confidence:").first).to_be_visible()
    # One grey line under the title; the live answer does not repeat it. A folded saved
    # answer keeps its stored notice as text, which is not a grey line.
    line = page.get_by_test_id("stCaptionContainer").filter(has_text=NOT_LEGAL_ADVICE_NOTICE)
    expect(line).to_have_count(1)
    expect(line).to_be_visible()
    expect(page.get_by_text(UNAVAILABLE)).to_have_count(0)
    # One question, three groups.
    for group in ("Steps to follow", "What the law says", "Documents"):
        expect(page.get_by_role("heading", name=group, exact=True)).to_be_visible()
    # Later steps are folded until asked.
    expect(_state(page, 3)).to_have_count(0)
    page.get_by_role("button", name=re.compile(r"^Show all \d+ steps$")).click()
    expect(_state(page, 3)).to_be_visible(timeout=WAIT_MS)
    with page.expect_download() as download:
        page.get_by_role("button", name="Download checklist").first.click()
    text = Path(download.value.path()).read_text(encoding="utf-8")
    assert NOT_LEGAL_ADVICE_NOTICE in text
    assert "](https://" in text
    history = page.get_by_test_id("stExpander")
    history.locator("summary").filter(has_text=re.compile(r"\d{2}:\d{2} Answer$")).first.click()
    # The question of a saved answer shows without opening it.
    expect(page.get_by_text(SEED_QUESTION, exact=True).last).to_be_visible(timeout=WAIT_MS)


def _box(page: Any, number: int) -> Any:
    return page.get_by_test_id("stCheckbox").filter(has_text=f"Step {number} done")


def _state(page: Any, number: int) -> Any:
    return page.get_by_role("checkbox", name=f"Step {number} done")


def test_ticked_step_is_there_after_a_new_login(
    page: Any,
    browser: Any,
    browser_context_args: dict[str, Any],
    make_user: Callable[[str], tuple[str, str]],
    fail_on_unexpected_404: Callable[[Any], None],
) -> None:
    email, password = make_user("user")
    login(page, email, password)
    _open_ask(page)
    page.get_by_label("Question", exact=True).fill(SEED_QUESTION)
    page.get_by_role("button", name="Find an answer", exact=True).click()
    expect(_state(page, 1)).not_to_be_checked(timeout=WAIT_MS)
    _box(page, 1).locator("label").click()
    expect(page.get_by_text("Ticked on")).to_have_count(1, timeout=WAIT_MS)
    expect(_state(page, 1)).to_be_checked()
    # The tick reruns the page: the checklist must stay on the screen.
    expect(page.get_by_text("Confidence:").first).to_be_visible()

    context = browser.new_context(**browser_context_args)
    try:
        other = context.new_page()
        fail_on_unexpected_404(other)
        login(other, email, password)
        _open_ask(other)
        expect(other.get_by_role("heading", name="Saved checklists")).to_be_visible(timeout=WAIT_MS)
        saved = other.get_by_test_id("stExpander").filter(has_text="Checklist pesel")
        saved.locator("summary").click()
        expect(_state(other, 1)).to_be_checked(timeout=WAIT_MS)
        expect(_state(other, 2)).not_to_be_checked()
        # A tick inside the expander must not close it.
        _box(other, 2).locator("label").click()
        expect(other.get_by_text(re.compile(r"^2 of \d+ steps ticked$"))).to_be_visible(
            timeout=WAIT_MS
        )
        expect(_state(other, 2)).to_be_checked()
        _box(other, 1).locator("label").click()
        expect(other.get_by_text(re.compile(r"^1 of \d+ steps ticked$"))).to_be_visible(
            timeout=WAIT_MS
        )
        expect(_state(other, 1)).not_to_be_checked()
    finally:
        context.close()


def test_user_erases_own_data(page: Any, make_user: Callable[[str], tuple[str, str]]) -> None:
    email, password = make_user("user")
    login(page, email, password)
    _open_ask(page)
    page.get_by_label("Question", exact=True).fill(SEED_QUESTION)
    page.get_by_role("button", name="Find an answer", exact=True).click()
    expect(_state(page, 1)).not_to_be_checked(timeout=WAIT_MS)
    _box(page, 1).locator("label").click()
    expect(page.get_by_text("Ticked on")).to_have_count(1, timeout=WAIT_MS)

    page.get_by_role("button", name="Erase my data", exact=True).click()
    page.get_by_role("button", name="Confirm", exact=True).click()
    expect(page.get_by_text(ERASED, exact=True)).to_be_visible(timeout=WAIT_MS)
    expect(page.get_by_text("No answers yet.", exact=True)).to_be_visible(timeout=WAIT_MS)
    expect(page.get_by_test_id("stCheckbox")).to_have_count(0)

    # Also from the database: a new page load has no session state.
    page.goto("/ask")
    wait_idle(page, page.get_by_role("heading", name="What do you need to know?"))
    expect(page.get_by_text("No answers yet.", exact=True)).to_be_visible(timeout=WAIT_MS)
    expect(page.get_by_role("heading", name="Saved checklists")).to_have_count(0)


def test_user_deletes_one_history_entry(
    page: Any, make_user: Callable[[str], tuple[str, str]]
) -> None:
    email, password = make_user("user")
    login(page, email, password)
    _open_ask(page)
    page.get_by_label("Question", exact=True).fill(SEED_QUESTION)
    page.get_by_role("button", name="Find an answer", exact=True).click()
    entry = page.get_by_test_id("stExpander").filter(has_text=re.compile(r"\d{2}:\d{2} Answer"))
    expect(entry).to_have_count(1, timeout=WAIT_MS)

    entry.locator("summary").click()
    entry.get_by_role("button", name="Delete", exact=True).click()
    entry.get_by_role("button", name="Confirm", exact=True).click()

    expect(page.get_by_text("Deleted.", exact=True)).to_be_visible(timeout=WAIT_MS)
    expect(page.get_by_text("No answers yet.", exact=True)).to_be_visible(timeout=WAIT_MS)


def _approve_revision(store: PostgreSQLStore, slug: str, text: str) -> None:
    body = f"""\
schema_version: 2
slug: {slug}
title: "E2E {slug}"
aliases:
  - "{slug}"
steps:
  - key: only-step
    text: "{text}"
    source_url: https://example.gov.pl/e2e
    last_checked: 2026-11-01
    verify_with_office: "Ask the office."
"""
    store.procedure_repository().save(
        parse_procedure_yaml(body, date.today()), "e2e@example.com", approved=True
    )


def test_history_warns_after_a_newer_revision_is_approved(
    page: Any, make_user: Callable[[str], tuple[str, str]], store: PostgreSQLStore
) -> None:
    slug = f"staleanswer{uuid4().hex[:8]}"
    _approve_revision(store, slug, "First text.")
    email, password = make_user("user")
    login(page, email, password)
    _open_ask(page)
    page.get_by_label("Question", exact=True).fill(slug)
    page.get_by_role("button", name="Find an answer", exact=True).click()
    entry = page.get_by_test_id("stExpander").filter(has_text=re.compile(r"\d{2}:\d{2} Answer"))
    expect(entry).to_have_count(1, timeout=WAIT_MS)
    warning = page.get_by_text("Revision 2 is approved now.")
    expect(warning).to_have_count(0)

    _approve_revision(store, slug, "Second text.")
    page.goto("/ask")
    wait_idle(page, page.get_by_role("heading", name="What do you need to know?"))
    expect(warning).to_be_visible(timeout=WAIT_MS)

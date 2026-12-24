"""Browser check of the Ask page against the Docker stack (no model, no worker)."""

import re
from collections.abc import Callable
from typing import Any

import pytest
from playwright.sync_api import expect

from config.settings import Settings
from core.notices import NOT_LEGAL_ADVICE_NOTICE

from .helpers import WAIT_MS, login, wait_idle

pytestmark = pytest.mark.e2e

# Same text as T1 SEED_QUESTIONS["pesel"]: a clear match that never needs the model.
SEED_QUESTION = "How do I get a PESEL as a non-EU citizen?"
COOKIE = Settings().auth_cookie_name
UNAVAILABLE = "The assistant is not available. Try again later."


def test_user_asks_seed_question_and_sees_cited_checklist(
    page: Any, make_user: Callable[[str], tuple[str, str]]
) -> None:
    email, password = make_user("user")
    login(page, email, password)
    # The cookie is written by the page script: a full navigation needs it set first.
    page.wait_for_function("name => document.cookie.includes(name + '=')", arg=COOKIE)
    page.goto("/ask")
    wait_idle(page, page.get_by_role("heading", name="Ask"))
    # The notice is on the page before the first question (a new user has no history).
    notice = page.get_by_text(NOT_LEGAL_ADVICE_NOTICE, exact=True)
    expect(page.get_by_text("No answers yet.", exact=True)).to_be_visible(timeout=WAIT_MS)
    expect(notice).to_have_count(1)
    expect(notice).to_be_visible()

    page.get_by_label("Question", exact=True).fill(SEED_QUESTION)
    page.get_by_role("button", name="Ask", exact=True).click()

    source = page.get_by_role("link", name="Source", exact=True).first
    expect(source).to_be_visible(timeout=WAIT_MS)
    expect(source).to_have_attribute("href", re.compile(r"^https://"))
    expect(page.get_by_text("Confidence:").first).to_be_visible()
    # Above the question box and under the live answer.
    banners = page.get_by_test_id("stAlert").filter(has_text=NOT_LEGAL_ADVICE_NOTICE)
    expect(banners).to_have_count(2)
    expect(banners.first).to_be_visible()
    expect(banners.last).to_be_visible()
    expect(page.get_by_text(UNAVAILABLE)).to_have_count(0)
    history = page.get_by_test_id("stExpander")
    history.locator("summary").filter(has_text=re.compile(r"\d{2}:\d{2} Answer$")).first.click()
    expect(history.get_by_text(SEED_QUESTION, exact=True)).to_be_visible(timeout=WAIT_MS)

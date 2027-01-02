"""Ask page: questions that failed in the browser, against the stack with no model."""

import re
from collections.abc import Callable
from typing import Any

import pytest
from playwright.sync_api import expect

from config.settings import Settings

from .helpers import WAIT_MS, login, wait_idle

pytestmark = pytest.mark.e2e

COOKIE = Settings().auth_cookie_name
UNAVAILABLE = "The assistant is not available. Try again later."
PESEL_TITLE = "PESEL number for a foreign national"
CARD_TITLE = "Temporary residence permit and residence card"
CARD_TITLE_PL = "Zezwolenie na pobyt czasowy i karta pobytu"


def _ask(page: Any, question: str) -> None:
    page.get_by_label("Question", exact=True).fill(question)
    page.get_by_role("button", name="Find an answer", exact=True).click()


def test_live_findings(page: Any, make_user: Callable[[str], tuple[str, str]]) -> None:
    email, password = make_user("user")
    login(page, email, password)
    page.wait_for_function("name => document.cookie.includes(name + '=')", arg=COOKIE)
    page.goto("/ask")
    wait_idle(page, page.get_by_role("heading", name="What do you need to know?"))

    # The order makes each wait prove a new answer: the title or the result changes.
    _ask(page, "How do I get a PESEL number?")
    expect(page.get_by_text(PESEL_TITLE, exact=True)).to_be_visible(timeout=WAIT_MS)

    _ask(page, "How do I get a temporary residence permit?")
    expect(page.get_by_text(CARD_TITLE, exact=True)).to_be_visible(timeout=WAIT_MS)

    _ask(page, "How do I get a PESEL number at the municipal office?")
    expect(page.get_by_text(PESEL_TITLE, exact=True)).to_be_visible(timeout=WAIT_MS)

    _ask(page, "Jak złożyć wniosek o zezwolenie na pobyt czasowy?")
    expect(page.get_by_text(CARD_TITLE_PL, exact=True)).to_be_visible(timeout=WAIT_MS)

    _ask(page, "How to apply for a PESEL number?")
    expect(page.get_by_text(PESEL_TITLE, exact=True)).to_be_visible(timeout=WAIT_MS)

    _ask(page, "How do I get a PESEL if I have a residence card?")
    history = page.get_by_test_id("stExpander").locator("summary")
    expect(history.filter(has_text=re.compile("No reliable answer$"))).to_have_count(
        1, timeout=WAIT_MS
    )
    expect(page.get_by_text(UNAVAILABLE)).to_have_count(0)
    # The refusal names what Ask covers and links out, with no source for the question.
    main = page.get_by_test_id("stMain")
    expect(main.get_by_text("Ask covers these procedures:", exact=True)).to_be_visible()
    expect(main.get_by_text(PESEL_TITLE, exact=True)).to_be_visible()
    expect(main.get_by_role("link", name="Source", exact=True)).to_have_count(0)
    expect(main.get_by_role("link", name="Procedures", exact=True)).to_be_visible()
    main.get_by_role("link", name="Law on a date", exact=True).click()
    heading = page.get_by_role("heading", name="Law on a date", exact=True)
    expect(heading).to_be_visible(timeout=WAIT_MS)

"""Browser check of the "Law on a date" page against the Docker stack (fake embedding server)."""

from collections.abc import Callable
from datetime import date
from typing import Any

import pytest
from playwright.sync_api import expect

from agents.law_versions.index import index_wordings
from core.embeddings import EmbeddingClient
from core.law_versions.build import ArticleVersion, Status
from core.notices import NOT_LEGAL_ADVICE_NOTICE
from plugins.relational_db.postgres import PostgreSQLStore
from storage.qdrant_law import QdrantLawStore

from .helpers import WAIT_MS, login, wait_idle

pytestmark = pytest.mark.e2e

# A made-up law. The stored versions cannot be deleted; the stack is removed after the run.
LAW = "ZZ/2000/9"
CHANGED, UNTIL = date(2021, 1, 1), date(2025, 1, 1)
OLD = "Termin przedawnienia roszczeń wynosi dziesięć lat."
NEW = "Termin przedawnienia roszczeń wynosi sześć lat, z zastrzeżeniem art. 2."
# It shares no word with the question, so only the reference from art. 1 can show it.
REFERRED = "Bieg rozpoczyna się w dniu wymagalności."
VERSIONS = [
    ArticleVersion("1", 0, date(2019, 1, 1), CHANGED, OLD, Status.VERIFIED),
    ArticleVersion("1", 1, CHANGED, None, NEW, Status.VERIFIED),
    ArticleVersion("2", 0, date(2019, 1, 1), None, REFERRED, Status.VERIFIED),
]


@pytest.fixture
def dated_law(store: PostgreSQLStore) -> None:
    """The law saved and indexed as the weekly job does it."""
    store.law_version_store().save(LAW, VERSIONS, UNTIL)
    with QdrantLawStore() as vectors, EmbeddingClient() as embedder:
        vectors.ensure_collection()
        index_wordings(LAW, VERSIONS, embedder, vectors)


def _ask(page: Any, on: str) -> None:
    """Ask on the day *on*, given as eight digits: year, month, day."""
    page.get_by_role("textbox", name="Question", exact=True).fill("termin przedawnienia roszczeń")
    # The date box has one field per part; typing moves on to the next one.
    page.get_by_role("spinbutton", name="year, Date of the case").click()
    page.keyboard.type(on)
    page.keyboard.press("Tab")
    page.get_by_role("button", name="Find the law", exact=True).click()


def test_the_date_picks_the_wording_and_its_references(
    page: Any, make_user: Callable[[str], tuple[str, str]], dated_law: None
) -> None:
    login(page, *make_user("user"))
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

    page.get_by_role("button", name="Local version").first.click()
    window = page.get_by_role("dialog")
    expect(window.get_by_text(NEW, exact=True)).to_be_visible(timeout=WAIT_MS)
    page.keyboard.press("Escape")
    expect(window).to_have_count(0)
    expect(new).to_be_visible()

    page.get_by_role("button", name="History").first.click()
    window = page.get_by_role("dialog")
    expect(window.get_by_text(f"-{OLD}")).to_be_visible(timeout=WAIT_MS)
    expect(window.get_by_text(f"+{NEW}")).to_be_visible()

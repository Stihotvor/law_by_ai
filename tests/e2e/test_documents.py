"""Browser check of the Documents page against the Docker stack."""

import re
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import pytest
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import expect

from config.settings import Settings
from plugins.relational_db.postgres import PostgreSQLStore

from .helpers import WAIT_MS, login, wait_idle

pytestmark = pytest.mark.e2e

COOKIE = Settings().auth_cookie_name


def _open_documents(page: Any, email: str, password: str) -> None:
    login(page, email, password)
    page.wait_for_function("name => document.cookie.includes(name + '=')", arg=COOKIE)
    page.goto("/documents")
    wait_idle(page, page.get_by_role("heading", name="Documents"))
    page.get_by_role("textbox", name="Search", exact=True).fill("E2E")
    page.get_by_role("button", name="Apply", exact=True).click()
    expect(page.get_by_text("3 documents.")).to_be_visible(timeout=WAIT_MS)


def _pick(page: Any, title: str) -> None:
    box = page.get_by_test_id("stSelectbox").filter(has_text="Document").get_by_role("combobox")
    option = page.get_by_role("option", name=re.compile(re.escape(title)))
    expect(box).to_be_visible(timeout=WAIT_MS)
    # A rerun right after Apply can close the popover, so open it again if it closed.
    for _ in range(4):
        box.click()
        try:
            option.wait_for(state="visible", timeout=5000)
            break
        except PlaywrightTimeoutError:
            continue
    option.click()
    # The title is in the table too, so look at the details only.
    wait_idle(page, page.get_by_test_id("stText").filter(has_text=title))
    expect(page.get_by_text("Source: e2e-source")).to_be_visible(timeout=WAIT_MS)


def _review(page: Any, action: str, done: str) -> None:
    page.get_by_role("button", name=action, exact=True).click()
    page.get_by_role("button", name="Confirm", exact=True).click()
    expect(page.get_by_text(done, exact=True)).to_be_visible(timeout=WAIT_MS)


def test_user_sees_rows_no_review_buttons_and_new_tab_link(
    page: Any, make_user: Callable[[str], tuple[str, str]], seeded_documents: tuple[str, ...]
) -> None:
    email, password = make_user("user")
    _open_documents(page, email, password)

    _pick(page, "E2E link row")
    link = page.get_by_role("link", name="Source", exact=True)
    expect(link).to_have_attribute("target", "_blank", timeout=WAIT_MS)
    expect(page.get_by_role("button", name="Approve", exact=True)).to_have_count(0)
    expect(page.get_by_role("button", name="Reject", exact=True)).to_have_count(0)


def test_each_of_several_filters_counts(
    page: Any, make_user: Callable[[str], tuple[str, str]], seeded_documents: tuple[str, ...]
) -> None:
    """Every second filter was lost: the box went back to the text before it."""
    _open_documents(page, *make_user("user"))
    box = page.get_by_role("textbox", name="Search", exact=True)
    apply = page.get_by_role("button", name="Apply", exact=True)

    for text, total in (("E2E link", 1), ("E2E", 3), ("E2E reject", 1)):
        box.fill(text)
        apply.click()
        expect(page.get_by_text(f"{total} documents.")).to_be_visible(timeout=WAIT_MS)
        expect(box).to_have_value(text)


def test_admin_must_read_a_text_that_changed_before_confirm(
    page: Any,
    admin_credentials: tuple[str, str],
    seeded_documents: tuple[str, ...],
    store: PostgreSQLStore,
) -> None:
    _open_documents(page, *admin_credentials)
    _pick(page, "E2E approve me")
    page.get_by_role("button", name="Approve", exact=True).click()
    confirm = page.get_by_role("button", name="Confirm", exact=True)
    expect(confirm).to_be_visible(timeout=WAIT_MS)

    store.upsert_document_by_source_url(
        {
            "title": "E2E approve me",
            "content": "E2E new text.",
            "source": "e2e-source",
            "source_url": "https://example.invalid/e2e/approve",
            "last_updated": datetime.now(UTC),
        }
    )
    confirm.click()

    message = page.get_by_text("The text of this document changed.")
    expect(message).to_be_visible(timeout=WAIT_MS)
    expect(page.get_by_text("E2E new text.", exact=True)).to_be_visible(timeout=WAIT_MS)
    expect(page.get_by_text("Status: needs_review", exact=True)).to_be_visible(timeout=WAIT_MS)
    expect(confirm).to_have_count(0)

    _review(page, "Approve", "Document approved.")
    expect(message).to_have_count(0)


# Last: the seed cannot save a rejected address again.
def test_admin_approves_one_row_and_rejects_another(
    page: Any, admin_credentials: tuple[str, str], seeded_documents: tuple[str, ...]
) -> None:
    _open_documents(page, *admin_credentials)

    _pick(page, "E2E approve me")
    _review(page, "Approve", "Document approved.")
    expect(page.get_by_text("Status: approved", exact=True)).to_be_visible(timeout=WAIT_MS)

    _pick(page, "E2E reject me")
    _review(page, "Reject", "Document rejected.")
    expect(page.get_by_text("2 documents.")).to_be_visible(timeout=WAIT_MS)
    page.get_by_label("Document", exact=True).click()
    expect(page.get_by_role("option", name=re.compile("E2E reject me"))).to_have_count(0)

"""Browser check of the Documents page against the Docker stack."""

import re
import warnings
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import expect

from core.content_hash import text_digest
from core.security import ADMIN, RequestPrincipal, principal_context
from plugins.relational_db.postgres import PostgreSQLStore

from .helpers import (
    TWO_FRAMES_JS,
    WAIT_MS,
    fill_day,
    login,
    open_filters,
    open_select,
    review_in_to_approve,
    search_button,
    wait_idle,
)

pytestmark = pytest.mark.e2e


def _open_documents(page: Any, email: str, password: str) -> None:
    login(page, email, password)
    page.goto("/documents")
    wait_idle(page, page.get_by_role("heading", name="Documents"))
    page.get_by_role("textbox", name="Search", exact=True).fill("E2E")
    search_button(page).click()
    wait_idle(page, page.get_by_text("3 documents."))


def _approve_seeded(store: PostgreSQLStore, doc_ids: tuple[str, ...]) -> None:
    """A user sees approved documents only."""
    with principal_context(RequestPrincipal(email="e2e@example.com", role=ADMIN)):
        for doc_id in doc_ids:
            store.approve(doc_id, None, expected_hash=text_digest("E2E text."))


def _choose(page: Any, box: Any, option: Any) -> None:
    """Open the list of *box* and click *option*, as one step that can be tried again.

    A rerun or a scroll event can close the list at any moment, also between the option
    showing and the click. In CI the click has timed out with no option on the page, and
    no run has shown why. So each failed try is a warning that names what the box showed,
    and an open list without the option fails at once: that is not a closed list.
    """
    seen = ""
    for _ in range(4):
        # A scroll event closes the option list, so scroll first (see ``open_select``).
        box.scroll_into_view_if_needed()
        page.evaluate(TWO_FRAMES_JS)
        box.click()
        try:
            option.click(timeout=5000)
            return
        except PlaywrightTimeoutError:
            options = page.get_by_role("option").all_inner_texts()
            seen = (
                f"expanded={box.get_attribute('aria-expanded', timeout=5000)}, "
                f"value={box.input_value(timeout=5000)!r}, options={options}"
            )
            if options and option.count() == 0:
                break
            warnings.warn(f"the list is opened again: {seen}", stacklevel=2)
            # The next click must start from a box that does not have the focus.
            box.blur(timeout=5000)
    pytest.fail(f"the option could not be picked: {seen}", pytrace=False)


def _pick(page: Any, title: str) -> None:
    box = page.get_by_test_id("stSelectbox").filter(has_text="Document").get_by_role("combobox")
    option = page.get_by_role("option", name=re.compile(re.escape(title)))
    expect(box).to_be_visible(timeout=WAIT_MS)
    _choose(page, box, option)
    # The title is in the table too, so look at the details only.
    wait_idle(page, page.get_by_test_id("stText").filter(has_text=title))
    expect(page.get_by_text("Source: e2e-source")).to_be_visible(timeout=WAIT_MS)


def _back_to_documents(page: Any) -> None:
    page.goto("/documents")
    wait_idle(page, page.get_by_role("heading", name="Documents", exact=True))


def _review(page: Any, action: str, done: str) -> None:
    page.get_by_role("button", name=action, exact=True).click()
    page.get_by_role("button", name="Confirm", exact=True).click()
    wait_idle(page, page.get_by_text(done, exact=True))


def test_user_sees_rows_no_review_buttons_and_new_tab_link(
    page: Any,
    make_user: Callable[[str], tuple[str, str]],
    seeded_documents: tuple[str, ...],
    store: PostgreSQLStore,
) -> None:
    _approve_seeded(store, seeded_documents)
    email, password = make_user("user")
    _open_documents(page, email, password)

    _pick(page, "E2E link row")
    link = page.get_by_role("link", name="Source", exact=True)
    expect(link).to_have_attribute("target", "_blank", timeout=WAIT_MS)
    expect(page.get_by_role("button", name="Approve", exact=True)).to_have_count(0)
    expect(page.get_by_role("button", name="Reject", exact=True)).to_have_count(0)


def test_user_does_not_see_documents_that_wait_for_review(
    page: Any,
    make_user: Callable[[str], tuple[str, str]],
    seeded_documents: tuple[str, ...],
    store: PostgreSQLStore,
) -> None:
    _approve_seeded(store, seeded_documents[2:])
    login(page, *make_user("user"))
    page.goto("/documents")
    wait_idle(page, page.get_by_role("heading", name="Documents"))
    page.get_by_role("textbox", name="Search", exact=True).fill("E2E")
    search_button(page).click()
    wait_idle(page, page.get_by_text("1 documents."))
    expect(page.get_by_test_id("stSelectbox").filter(has_text="Status")).to_have_count(0)

    page.goto(f"/documents?document={seeded_documents[0]}")
    wait_idle(page, page.get_by_text("Document not found."))


def test_each_of_several_filters_counts(
    page: Any,
    make_user: Callable[[str], tuple[str, str]],
    seeded_documents: tuple[str, ...],
    store: PostgreSQLStore,
) -> None:
    """Every second filter was lost: the box went back to the text before it."""
    _approve_seeded(store, seeded_documents)
    _open_documents(page, *make_user("user"))
    box = page.get_by_role("textbox", name="Search", exact=True)
    apply = search_button(page)

    for text, total in (("E2E link", 1), ("E2E", 3), ("E2E reject", 1)):
        box.fill(text)
        apply.click()
        expect(page.get_by_text(f"{total} documents.")).to_be_visible(timeout=WAIT_MS)
        expect(box).to_have_value(text)


def test_date_filter_combines_with_the_status(
    page: Any, admin_credentials: tuple[str, str], seeded_documents: tuple[str, ...]
) -> None:
    _open_documents(page, *admin_credentials)
    apply = page.get_by_role("button", name="Apply filters", exact=True)
    today = datetime.now(UTC).date()

    open_filters(page)
    fill_day(page, "Updated here from", today + timedelta(days=1))
    open_filters(page)
    apply.click()
    expect(page.get_by_text("0 documents.")).to_be_visible(timeout=WAIT_MS)
    open_filters(page)
    fill_day(page, "Updated here from", today - timedelta(days=1))
    open_filters(page)
    status = page.get_by_test_id("stSelectbox").filter(has_text="Status")
    _choose(page, status.get_by_role("combobox"), page.get_by_role("option", name="Needs review"))
    open_filters(page)
    apply.click()
    expect(page.get_by_text("3 documents.")).to_be_visible(timeout=WAIT_MS)
    # Apply closes the filters, so the results are not covered.
    expect(page.get_by_test_id("stPopoverBody")).to_be_hidden(timeout=WAIT_MS)
    expect(page.get_by_text("Active filters: Status: Needs review")).to_be_visible()

    page.get_by_role("button", name="Clear filters", exact=True).click()
    expect(page.get_by_text("Active filters:")).to_have_count(0, timeout=WAIT_MS)
    expect(page.get_by_role("textbox", name="Search", exact=True)).to_have_value("E2E")
    open_filters(page)
    expect(status.get_by_role("combobox")).to_have_value("All")
    expect(page.get_by_role("spinbutton", name="year, Updated here from")).to_have_text("yyyy")


def test_wrong_dates_are_said_while_the_filters_are_closed(
    page: Any, admin_credentials: tuple[str, str], seeded_documents: tuple[str, ...]
) -> None:
    _open_documents(page, *admin_credentials)
    today = datetime.now(UTC).date()
    open_filters(page)
    fill_day(page, "Updated here from", today)
    open_filters(page)
    fill_day(page, "Updated here to", today - timedelta(days=1))
    page.mouse.click(5, 5)  # outside the popover: it closes
    expect(page.get_by_test_id("stPopoverBody")).to_be_hidden(timeout=WAIT_MS)

    search_button(page).click()

    message = page.get_by_text("The first date must not be after the last date.")
    expect(message.filter(visible=True)).to_have_count(1, timeout=WAIT_MS)


def test_admin_must_read_a_text_that_changed_before_confirm(
    page: Any,
    admin_credentials: tuple[str, str],
    seeded_documents: tuple[str, ...],
    store: PostgreSQLStore,
) -> None:
    _open_documents(page, *admin_credentials)
    _pick(page, "E2E approve me")
    review_in_to_approve(page)
    page.get_by_role("button", name="Approve", exact=True).click()
    confirm = page.get_by_role("button", name="Confirm", exact=True)
    wait_idle(page, confirm)

    seeded = store.get_document(seeded_documents[0])
    assert seeded is not None
    store.upsert_document_by_source_url(
        {
            "title": "E2E approve me",
            "content": "E2E new text.",
            "source": "e2e-source",
            "source_url": seeded["source_url"],
            "last_updated": datetime.now(UTC),
        }
    )
    confirm.click()

    message = page.get_by_text("The text of this document changed.")
    wait_idle(page, message)
    expect(page.get_by_text("E2E new text.", exact=True)).to_be_visible(timeout=WAIT_MS)
    expect(page.get_by_text("Status: needs_review", exact=True)).to_be_visible(timeout=WAIT_MS)
    expect(confirm).to_have_count(0)

    _review(page, "Approve", "Document approved.")
    expect(message).to_have_count(0)


def test_admin_approves_one_row_and_rejects_another(
    page: Any, admin_credentials: tuple[str, str], seeded_documents: tuple[str, ...]
) -> None:
    _open_documents(page, *admin_credentials)

    _pick(page, "E2E approve me")
    review_in_to_approve(page)
    _review(page, "Approve", "Document approved.")

    _back_to_documents(page)
    _pick(page, "E2E approve me")
    expect(page.get_by_role("button", name="Review in To approve", exact=True)).to_have_count(0)
    expect(page.get_by_role("button", name="Delete document", exact=True)).to_be_visible(
        timeout=WAIT_MS
    )

    _pick(page, "E2E reject me")
    review_in_to_approve(page)
    _review(page, "Reject", "Document rejected.")

    _back_to_documents(page)
    wait_idle(page, page.get_by_text("2 documents."))
    open_select(page, "Document")
    expect(page.get_by_role("option", name=re.compile("E2E reject me"))).to_have_count(0)


def test_related_laws_have_a_title_and_open_in_law_on_a_date(
    page: Any,
    store: PostgreSQLStore,
    make_user: Callable[[str], tuple[str, str]],
    linked_law: tuple[str, str],
) -> None:
    document_id, target = linked_law
    login(page, *make_user("user"))
    page.goto(f"/documents?document={document_id}")
    wait_idle(page, page.get_by_role("heading", name="This law refers to"))
    expect(page.get_by_text("(cites), not in Documents")).to_be_visible(timeout=WAIT_MS)
    official = page.get_by_role("link", name="Official source").last
    expect(official).to_have_attribute(
        "href", f"https://api.sejm.gov.pl/eli/acts/{target}/text.html"
    )
    page.get_by_role("button", name=f"Read in Law on a date: {target}").click()
    wait_idle(page, page.get_by_role("heading", name="Law on a date"))
    tab = page.get_by_role("tab", name="Read a law")
    expect(tab).to_have_attribute("aria-selected", "true", timeout=WAIT_MS)
    law = page.get_by_role("combobox", name="Law")
    expect(law).to_have_value(target, timeout=WAIT_MS)

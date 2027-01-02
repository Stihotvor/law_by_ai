"""Browser check of the Fetch page against the Docker stack and its Celery worker.

The worker serves the Sejm ELI API from ``tests/smoke/fixtures``: DU/2024/1 exists, every
other act gives 404. ``paused_worker`` keeps a task PENDING.
"""

import re
import time
from collections.abc import Callable
from typing import Any

import pytest
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import expect

from plugins.relational_db.postgres import PostgreSQLStore

from .helpers import (
    TWO_FRAMES_JS,
    WAIT_MS,
    login,
    open_select,
    review_in_to_approve,
    search_button,
    wait_idle,
)

pytestmark = pytest.mark.e2e

QUEUED = "Queued."
WAITING = "Waiting for a worker. If this lasts, the task may have expired."
EXPIRED = "No result yet. The task may have expired. Press Refresh status or fetch again."
WAITING_TIMEOUT_MS = 45_000
EXPIRED_TIMEOUT_MS = 110_000
QUIET_WINDOW_MS = 10_000
# Shorter than the 2 s poll timer, so a live timer still fails the quiet window.
SETTLE_MS = 1_000
# One rerun of the page sends far fewer frames than this.
MAX_BURST_FRAMES = 200


SAVED = re.compile(r"^Saved: Ustawa testowa do testu dymnego\. Document id: (\S+)\. Source: ")
NOT_FOUND = "The source has no such document."
# Five polls, one every 2 s: 10 s, plus or minus one poll.
POLLS = 5
POLLS_MIN_S = 8.0
POLLS_MAX_S = 12.0


def _open_fetch(page: Any, credentials: tuple[str, str]) -> list[Any]:
    """Log in, open the Fetch page and return the list of its websockets."""
    login(page, *credentials)
    sockets = _track_sockets(page)
    page.goto("/fetch")
    wait_idle(page, page.get_by_role("heading", name="Fetch a document"))
    return sockets


def _submit(page: Any, external_id: str) -> None:
    page.get_by_label("Document id or URL (for example DU/2024/1)").fill(external_id)
    page.get_by_role("button", name="Fetch document", exact=True).click()


def _expect_no_refresh(page: Any, socket: Any, final: Any) -> None:
    """Fail when the page still refreshes by itself after the *final* text shows."""
    wait_idle(page, final)
    _drain_frames(socket)
    with pytest.raises(PlaywrightTimeoutError):
        socket.wait_for_event("framereceived", timeout=QUIET_WINDOW_MS)


def _track_sockets(page: Any) -> list[Any]:
    """Keep every websocket the page opens from now on."""
    sockets: list[Any] = []
    page.on("websocket", lambda ws: sockets.append(ws))
    return sockets


def _drain_frames(socket: Any) -> None:
    """Return at the first gap of SETTLE_MS; the last frames of a rerun come in one burst."""
    for _ in range(MAX_BURST_FRAMES):
        try:
            socket.wait_for_event("framereceived", timeout=SETTLE_MS)
        except PlaywrightTimeoutError:
            return
    pytest.fail("the page still receives frames without a gap")


@pytest.mark.usefixtures("paused_worker")
def test_fetch_page_polls_then_stops_without_worker(
    page: Any, admin_credentials: tuple[str, str]
) -> None:
    sockets = _open_fetch(page, admin_credentials)
    open_select(page, "Source")
    page.get_by_role("option", name="sejm_eli", exact=True).click()
    _submit(page, "DU/2020/1")

    # No click after the submit: the fragment timer alone moves the text on.
    expect(page.get_by_text(QUEUED, exact=True)).to_be_visible(timeout=WAIT_MS)
    expect(page.get_by_text(WAITING, exact=True)).to_be_visible(timeout=WAITING_TIMEOUT_MS)
    expect(page.get_by_text(EXPIRED, exact=True)).to_be_visible(timeout=EXPIRED_TIMEOUT_MS)

    _expect_no_refresh(page, sockets[-1], page.get_by_text(EXPIRED, exact=True))

    expect(page.get_by_role("button", name="Refresh status", exact=True)).to_be_visible()
    expect(page.get_by_role("button", name="Retry", exact=True)).to_have_count(0)


def test_pasted_url_of_a_foreign_host_is_invalid(
    page: Any, admin_credentials: tuple[str, str]
) -> None:
    """The page refuses the URL itself: no task is queued, so no Refresh button shows."""
    _open_fetch(page, admin_credentials)
    _submit(page, "https://evil.example/eli/acts/DU/2024/1")
    expect(page.get_by_text("Invalid document id for this source.", exact=True)).to_be_visible(
        timeout=WAIT_MS
    )
    expect(page.get_by_role("button", name="Refresh status", exact=True)).to_have_count(0)


def test_saved_document_shows_its_title_and_polling_stops(
    page: Any,
    admin_credentials: tuple[str, str],
    paused_worker: Callable[[], None],
    store: PostgreSQLStore,
) -> None:
    """QA-024 and QA-025: a poll every 2 s until the worker saves, then none. No click."""
    sockets = _open_fetch(page, admin_credentials)
    _submit(page, "DU/2024/1")
    wait_idle(page, page.get_by_text(QUEUED, exact=True))

    # The browser sends one frame for each poll of the fragment timer. The first one only
    # starts the clock.
    sockets[-1].wait_for_event("framesent", timeout=WAIT_MS)
    first = time.monotonic()
    for _ in range(POLLS):
        sockets[-1].wait_for_event("framesent", timeout=WAIT_MS)
    assert POLLS_MIN_S <= time.monotonic() - first <= POLLS_MAX_S

    paused_worker()
    saved = page.get_by_text(SAVED)
    expect(saved).to_be_visible(timeout=WAIT_MS)
    match = SAVED.match(saved.inner_text())
    assert match is not None
    try:
        _expect_no_refresh(page, sockets[-1], saved)
        expect(page.get_by_role("button", name="Retry", exact=True)).to_have_count(0)
    finally:
        store.delete_document(match[1])


def test_failed_fetch_shows_reason_and_retry_and_polling_stops(
    page: Any, admin_credentials: tuple[str, str]
) -> None:
    """QA-026: the worker ends the task with FAILURE; the page shows it with no click."""
    sockets = _open_fetch(page, admin_credentials)
    _submit(page, "DU/2024/2")

    reason = page.get_by_text(NOT_FOUND, exact=True)
    expect(reason).to_be_visible(timeout=WAIT_MS)
    expect(page.get_by_role("button", name="Retry", exact=True)).to_be_visible()
    _expect_no_refresh(page, sockets[-1], reason)


def test_fetch_page_upload_saves_a_document(
    page: Any, admin_credentials: tuple[str, str], tmp_path: Any
) -> None:
    """A file above 1 MB passes the server limit and reaches the worker."""
    title = f"Pismo {time.time_ns() % 10**8}"  # short: the uploader cuts long names
    path = tmp_path / f"{title}.txt"
    # Mostly spaces: the parser drops none, and the content is new in each run.
    path.write_text(f"Przesłane pismo {time.time_ns()}.\n" + " " * 1_500_000, encoding="utf-8")
    _open_fetch(page, admin_credentials)

    page.locator('[data-testid="stFileUploader"] input[type="file"]').set_input_files(str(path))
    expect(page.get_by_text(path.name)).to_be_visible(timeout=WAIT_MS)
    page.get_by_role("button", name="Upload file", exact=True).click()

    saved = page.get_by_text(re.compile(rf"^Saved: {title}\. Document id: \S+\. "))
    expect(saved).to_be_visible(timeout=WAITING_TIMEOUT_MS)
    expect(saved).to_contain_text("uploaded file (no public link)")

    page.goto("/documents")
    wait_idle(page, page.get_by_role("heading", name="Documents"))
    page.get_by_role("textbox", name="Search", exact=True).fill(title)
    search_button(page).click()
    wait_idle(page, page.get_by_text("1 documents."))
    box = page.get_by_test_id("stSelectbox").filter(has_text="Document").get_by_role("combobox")
    # A scroll closes the option list, so scroll first and let the event pass (see open_select).
    box.scroll_into_view_if_needed()
    page.evaluate(TWO_FRAMES_JS)
    box.click()
    page.get_by_role("option", name=re.compile(title)).click()
    expect(page.get_by_text("Source: uploaded file (no public link)")).to_be_visible(
        timeout=WAIT_MS
    )
    review_in_to_approve(page)
    page.get_by_role("button", name="Approve", exact=True).click()
    page.get_by_role("button", name="Confirm", exact=True).click()
    expect(page.get_by_text("Document approved.")).to_be_visible(timeout=WAIT_MS)

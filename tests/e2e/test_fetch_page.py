"""Browser check of the Fetch page polling against the Docker stack (no Celery worker)."""

from typing import Any

import pytest
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import expect

from .helpers import WAIT_MS, login, wait_idle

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


def test_fetch_page_polls_then_stops_without_worker(
    page: Any, admin_credentials: tuple[str, str]
) -> None:
    login(page, *admin_credentials)
    sockets = _track_sockets(page)
    page.goto("/fetch")
    wait_idle(page, page.get_by_role("heading", name="Fetch a document"))

    page.get_by_label("Source", exact=True).click()
    page.get_by_role("option", name="sejm_eli", exact=True).click()
    page.get_by_label("Document id or URL (for example DU/2024/1)").fill("DU/2020/1")
    page.get_by_role("button", name="Fetch", exact=True).click()

    # No click after the submit: the fragment timer alone moves the text on.
    expect(page.get_by_text(QUEUED, exact=True)).to_be_visible(timeout=WAIT_MS)
    expect(page.get_by_text(WAITING, exact=True)).to_be_visible(timeout=WAITING_TIMEOUT_MS)
    expect(page.get_by_text(EXPIRED, exact=True)).to_be_visible(timeout=EXPIRED_TIMEOUT_MS)

    # Let the final full rerun finish, then watch for frames from a live timer.
    wait_idle(page, page.get_by_text(EXPIRED, exact=True))
    _drain_frames(sockets[-1])
    with pytest.raises(PlaywrightTimeoutError):
        sockets[-1].wait_for_event("framereceived", timeout=QUIET_WINDOW_MS)

    expect(page.get_by_role("button", name="Refresh status", exact=True)).to_be_visible()
    expect(page.get_by_role("button", name="Retry", exact=True)).to_have_count(0)


def test_pasted_url_of_a_foreign_host_is_invalid(
    page: Any, admin_credentials: tuple[str, str]
) -> None:
    """The page refuses the URL itself: no task is queued, so no Refresh button shows."""
    login(page, *admin_credentials)
    page.goto("/fetch")
    wait_idle(page, page.get_by_role("heading", name="Fetch a document"))
    field = page.get_by_label("Document id or URL (for example DU/2024/1)")
    field.fill("https://evil.example/eli/acts/DU/2024/1")
    page.get_by_role("button", name="Fetch", exact=True).click()
    expect(page.get_by_text("Invalid document id for this source.", exact=True)).to_be_visible(
        timeout=WAIT_MS
    )
    expect(page.get_by_role("button", name="Refresh status", exact=True)).to_have_count(0)

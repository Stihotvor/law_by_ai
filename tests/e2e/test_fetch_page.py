"""Browser check of the Fetch page polling against the Docker stack (no Celery worker)."""

from typing import Any

import pytest
from playwright.sync_api import expect

from .helpers import WAIT_MS, login, wait_idle

pytestmark = pytest.mark.e2e

QUEUED = "Queued."
WAITING = "Waiting for a worker. If this lasts, the task may have expired."
EXPIRED = "No result yet. The task may have expired. Press Refresh status or fetch again."
WAITING_TIMEOUT_MS = 45_000
EXPIRED_TIMEOUT_MS = 110_000
QUIET_WINDOW_MS = 10_000


def _record_frames(page: Any) -> list[str]:
    """Collect every websocket frame the page receives from now on."""
    frames: list[str] = []

    def on_socket(ws: Any) -> None:
        ws.on("framereceived", lambda payload: frames.append(str(payload)[:40]))

    page.on("websocket", on_socket)
    return frames


def test_fetch_page_polls_then_stops_without_worker(
    page: Any, admin_credentials: tuple[str, str]
) -> None:
    login(page, *admin_credentials)
    frames = _record_frames(page)
    page.goto("/fetch")
    wait_idle(page, page.get_by_role("heading", name="Fetch a document"))

    page.get_by_label("Source", exact=True).click()
    page.get_by_role("option", name="sejm_eli", exact=True).click()
    page.get_by_label("Document id (for example DU/2024/1)").fill("DU/2020/1")
    page.get_by_role("button", name="Fetch", exact=True).click()

    # No click after the submit: the fragment timer alone moves the text on.
    expect(page.get_by_text(QUEUED, exact=True)).to_be_visible(timeout=WAIT_MS)
    expect(page.get_by_text(WAITING, exact=True)).to_be_visible(timeout=WAITING_TIMEOUT_MS)
    expect(page.get_by_text(EXPIRED, exact=True)).to_be_visible(timeout=EXPIRED_TIMEOUT_MS)

    # Let the final full rerun finish, then watch for frames from a live timer.
    page.locator('[data-testid="stStatusWidget"]').wait_for(state="detached", timeout=WAIT_MS)
    frames.clear()
    page.wait_for_timeout(QUIET_WINDOW_MS)
    assert frames == [], f"{len(frames)} websocket frames after polling stopped"

    expect(page.get_by_role("button", name="Refresh status", exact=True)).to_be_visible()
    expect(page.get_by_role("button", name="Retry", exact=True)).to_have_count(0)

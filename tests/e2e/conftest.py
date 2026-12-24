"""Fixtures for the browser auth smoke tests."""

import os
import secrets
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse
from uuid import uuid4

import pytest
from playwright.sync_api import Page, Response

from core.security import tenant_context
from plugins.relational_db.postgres import PostgreSQLStore

READY_TIMEOUT_S = 120
# One more try for a failed browser test. Each retry is recorded, see below.
RETRIES = 1
RETRY_LOG = "retries.txt"

_ALLOWED_404_SUFFIXES = ("/_stcore/health", "/_stcore/host-config")


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Retry a failed browser test once (the hook sees every item, so filter by marker)."""
    for item in items:
        if item.get_closest_marker("e2e"):
            item.add_marker(pytest.mark.flaky(reruns=RETRIES))


def pytest_terminal_summary(
    terminalreporter: pytest.TerminalReporter, config: pytest.Config
) -> None:
    """Name each retried test and its first error, on the terminal and in the output folder.

    A test that passed on the retry is still a flaky test: the run is green, the record stays.
    """
    lines = []
    for report in terminalreporter.stats.get("rerun", []):
        crash = getattr(report.longrepr, "reprcrash", None)
        message = crash.message if crash else str(report.longrepr)
        lines.append(f"RETRIED {report.nodeid} ({report.when}): {message.splitlines()[0]}")
    if not lines:
        return
    terminalreporter.section("retried browser tests")
    for line in lines:
        terminalreporter.write_line(line)
    output = Path(config.getoption("--output"))
    output.mkdir(parents=True, exist_ok=True)
    (output / RETRY_LOG).write_text("\n".join(lines) + "\n")


def _is_allowlisted_404(url: str) -> bool:
    path = urlparse(url).path
    return path.endswith(_ALLOWED_404_SUFFIXES)


@pytest.fixture(autouse=True)
def fail_on_unexpected_404(page: Page) -> Iterator[Callable[[Page], None]]:
    """Fail the test on any 404 response other than Streamlit's own
    `_stcore/health` / `_stcore/host-config` probes (see #358: these two are
    Streamlit's internal routing probes, harmless, and not going away).

    Covers the default `page` automatically. A test that opens an extra
    browser context (for example to log in as a second user) must call the
    yielded tracker on each page it creates there too, or that page's
    responses go unobserved."""
    unexpected: list[str] = []
    tracked: list[Page] = []

    def _on_response(response: Response) -> None:
        if response.status == 404 and not _is_allowlisted_404(response.url):
            unexpected.append(f"{response.status} {response.url}")

    def _track(p: Page) -> None:
        p.on("response", _on_response)
        tracked.append(p)

    _track(page)
    yield _track
    for p in tracked:
        if not p.is_closed():
            p.remove_listener("response", _on_response)
    assert not unexpected, "unexpected 404 response(s):\n" + "\n".join(unexpected)


def _healthy(url: str) -> bool:
    if urlparse(url).scheme not in ("http", "https"):
        raise ValueError(f"E2E_BASE_URL must use http or https: {url!r}")
    try:
        # scheme validated above (http/https only)
        with urllib.request.urlopen(f"{url}/_stcore/health", timeout=5) as resp:  # noqa: S310
            return bool(resp.status == 200)
    except (urllib.error.URLError, OSError):
        return False


@pytest.fixture(scope="session", autouse=True)
def stack_url() -> str:
    url = os.environ.get("E2E_BASE_URL", "").rstrip("/")
    if not url:
        pytest.fail("stack not ready: E2E_BASE_URL is not set", pytrace=False)
    deadline = time.monotonic() + READY_TIMEOUT_S
    while time.monotonic() < deadline:
        if _healthy(url):
            return url
        threading.Event().wait(2.0)
    pytest.fail(
        f"stack not ready: {url}/_stcore/health did not answer in {READY_TIMEOUT_S} s",
        pytrace=False,
    )


@pytest.fixture(scope="session")
def browser_context_args(browser_context_args: dict[str, Any], stack_url: str) -> dict[str, Any]:
    return {**browser_context_args, "base_url": stack_url}


@pytest.fixture(scope="session")
def admin_credentials() -> tuple[str, str]:
    return os.environ["INIT_ADMIN_EMAIL"], os.environ["INIT_ADMIN_PASSWORD"]


@pytest.fixture(scope="session")
def store() -> Iterator[PostgreSQLStore]:
    db = PostgreSQLStore()
    yield db
    db.close()


@pytest.fixture(scope="session")
def admin(store: PostgreSQLStore, admin_credentials: tuple[str, str]) -> dict[str, Any]:
    user = store.get_login_user(admin_credentials[0])
    assert user is not None, "admin user not found"
    return dict(user)


@pytest.fixture
def make_user(store: PostgreSQLStore, admin: dict[str, Any]) -> Callable[[str], tuple[str, str]]:
    def _make(role: str) -> tuple[str, str]:
        email = f"e2e-{role}-{uuid4().hex[:8]}@example.com"
        password = secrets.token_urlsafe(16)
        with tenant_context(str(admin["tenant_id"])):
            store.create_user(
                email=email,
                password=password,
                role=role,
                tenant_id=admin["tenant_id"],
            )
        return email, password

    return _make


@pytest.fixture
def bump_session_version(store: PostgreSQLStore, admin: dict[str, Any]) -> Callable[[str], None]:
    def _bump(email: str) -> None:
        before = store.get_login_user(email)
        assert before is not None
        with tenant_context(str(admin["tenant_id"])):
            store.bump_session_version(before["id"])
        after = store.get_login_user(email)
        assert after is not None
        assert after["session_version"] == before["session_version"] + 1

    return _bump


DOC_IDS = ("e2e-doc-approve", "e2e-doc-reject", "e2e-doc-link")
_DOC_TITLES = ("E2E approve me", "E2E reject me", "E2E link row")


@pytest.fixture
def seeded_documents(store: PostgreSQLStore) -> Iterator[tuple[str, ...]]:
    """Three shared `needs_review` rows; deleted first so a re-run starts clean.

    The URLs are new each time: the store refuses the URL of a rejected document for good.
    """
    batch = uuid4().hex[:8]
    for doc_id in DOC_IDS:
        store.delete_document(doc_id)
    for doc_id, title in zip(DOC_IDS, _DOC_TITLES, strict=True):
        store.save_document(
            {
                "id": doc_id,
                "title": title,
                "content": "E2E text.",
                "source": "e2e-source",
                "source_url": f"https://example.invalid/e2e/{batch}/{doc_id}",
                "last_updated": datetime.now(UTC),
            }
        )
    yield DOC_IDS
    for doc_id in DOC_IDS:
        store.delete_document(doc_id)

"""Fixtures for the browser auth smoke tests."""

import os
import secrets
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlparse
from uuid import uuid4

import pytest
from playwright.sync_api import Page, Response
from sqlalchemy import create_engine

from agents.document_indexer import DocumentIndexer
from agents.law_versions.index import index_wordings
from config.settings import Settings
from core.content_hash import text_digest
from core.document_links import ActTitle, DocumentLink
from core.embeddings import EmbeddingClient
from core.security import ADMIN, RequestPrincipal, principal_context, tenant_context
from plugins.relational_db.act_titles import PostgresActTitleStore
from plugins.relational_db.document_links import PostgresDocumentLinkStore
from plugins.relational_db.graph_sync import PostgresGraphSyncQueue, QueueItem
from plugins.relational_db.postgres import PostgreSQLStore, apply_tenant_rls
from storage.git_versions import GitVersionRepository
from storage.qdrant import QdrantStore
from storage.qdrant_law import QdrantLawStore
from tasks.celery_app import app as celery_app

from .helpers import LAW, UNTIL, VERSIONS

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
    db = PostgreSQLStore(version_repository=GitVersionRepository(Settings().document_versions_path))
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


CHANGED_TITLE = "E2E changed act"


@pytest.fixture
def changed_document(store: PostgreSQLStore) -> Iterator[str]:
    """One shared document with two versions, saved as the fetch task saves it."""
    document = {
        "title": CHANGED_TITLE,
        "source": "e2e-source",
        "source_url": "https://example.invalid/e2e/changed",
    }
    doc_id = ""
    for hour, line in enumerate(("Old line.", "New line.")):
        doc_id = store.upsert_document_by_source_url(
            document
            | {
                "content": f"Art. 1.\n{line}\n",
                "last_updated": datetime.now(UTC) + timedelta(hours=hour),
            }
        ).document_id
    yield CHANGED_TITLE
    store.delete_document(doc_id)


@pytest.fixture
def approved_change(store: PostgreSQLStore, changed_document: str) -> str:
    """The changed document after its review, so that a user sees it."""
    (row,) = store.list_documents(query=changed_document, source="e2e-source").rows
    with principal_context(RequestPrincipal(email="e2e@example.com", role=ADMIN)):
        store.approve(row.id, None, expected_hash=text_digest("Art. 1.\nNew line.\n"))
    return changed_document


# id, title, text, area. The third one stays in review, so the search must not show it.
SEARCH_DOCS = (
    ("e2e-search-family", "E2E alimony act", "Alimenty na dziecko ustala sąd rodzinny.", "family"),
    ("e2e-search-taxes", "E2E tax act", "Ulga na dziecko w podatku dochodowym.", "taxes"),
    ("e2e-search-review", "E2E draft act", "Zasiłek na dziecko, projekt ustawy.", None),
)


@pytest.fixture
def dated_law(store: PostgreSQLStore) -> None:
    """The law saved and indexed as the weekly job does it."""
    store.law_version_store().save(LAW, VERSIONS, UNTIL)
    with QdrantLawStore() as vectors, EmbeddingClient() as embedder:
        vectors.ensure_collection()
        index_wordings(LAW, VERSIONS, embedder, vectors)


@pytest.fixture
def searchable_documents(store: PostgreSQLStore) -> Iterator[None]:
    """Three indexed shared documents, two of them approved.

    The fixture indexes them itself, so a test does not wait for the worker.
    """

    def clean(vectors: QdrantStore) -> None:
        for doc_id, *_ in SEARCH_DOCS:
            store.delete_document(doc_id)
            vectors.delete_document(doc_id)

    with QdrantStore() as vectors, EmbeddingClient() as embedder:
        vectors.ensure_collection()
        clean(vectors)
        indexer = DocumentIndexer(store.chunk_store(), embedder, vectors)
        for doc_id, title, content, area in SEARCH_DOCS:
            store.save_document(
                {
                    "id": doc_id,
                    "title": title,
                    "content": content,
                    "source": "e2e-source",
                    "source_url": f"https://example.org/{doc_id}",
                    "last_updated": datetime.now(UTC),
                }
            )
            if area is not None:
                with principal_context(RequestPrincipal(email="e2e@example.com", role=ADMIN)):
                    store.approve(doc_id, area, expected_hash=text_digest(content))
            indexer.index(doc_id)
        yield
        clean(vectors)


WORKER_REPLY_S = 20.0


def _wait_consuming(expected: bool) -> None:
    """Wait until the worker reports that it reads the default queue, or that it does not."""
    deadline = time.monotonic() + WORKER_REPLY_S
    while time.monotonic() < deadline:
        # None: no worker answered in time. {name: []}: a worker that reads no queue.
        queues = celery_app.control.inspect(timeout=1.0).active_queues()
        if queues and all(bool(found) is expected for found in queues.values()):
            return
    pytest.fail(f"the Celery worker did not report consuming={expected} in {WORKER_REPLY_S} s")


@pytest.fixture
def paused_worker() -> Iterator[Callable[[], None]]:
    """The worker runs but takes no task until the test calls the yielded function."""
    queue = celery_app.conf.task_default_queue

    def _resume() -> None:
        celery_app.control.add_consumer(queue)
        _wait_consuming(True)

    celery_app.control.cancel_consumer(queue)
    try:
        _wait_consuming(False)
        yield _resume
    finally:
        # A task that the test left in the queue must not run in a later test.
        celery_app.control.purge()
        _resume()


@pytest.fixture
def linked_law(store: PostgreSQLStore, dated_law: None) -> Iterator[tuple[str, str]]:
    """``(document_id, target)``: an approved law that cites one outside Documents.

    The link is written here, as the graph sync would write it, and the document is taken
    off the sync queue, so that the worker does not build its links again.
    """
    engine = create_engine(Settings().postgres_url)
    apply_tenant_rls(engine)
    document_id, text = "e2e-linking-law", "E2E linking text."
    store.delete_document(document_id)
    store.save_document(
        {
            "id": document_id,
            "title": "E2E linking law",
            "content": text,
            "source": "e2e-source",
            "source_url": f"https://example.invalid/e2e/{uuid4().hex[:8]}/linking",
            "metadata": {"eli": "DU/2000/999001"},
            "last_updated": datetime.now(UTC),
        }
    )
    with principal_context(RequestPrincipal(email="e2e@example.com", role=ADMIN)):
        store.approve(document_id, None, expected_hash=text_digest(text))
    PostgresGraphSyncQueue(engine).done(QueueItem(document_id, 1))
    links = PostgresDocumentLinkStore(engine)
    law = links.read_law(document_id)
    assert law is not None
    link = DocumentLink("DU/2000/999001#art-1", "CITES", LAW, None, "E2E quote")
    links.replace_links(law, [link])
    PostgresActTitleStore(engine).save(ActTitle(LAW, "E2E cited act", True, True))
    yield document_id, LAW
    engine.dispose()
    store.delete_document(document_id)

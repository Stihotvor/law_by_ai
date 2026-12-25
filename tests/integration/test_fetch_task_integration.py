"""Celery task ``fetch_document`` with a real PostgreSQL store.

Wiring under test: task -> fetcher -> rejection check -> store. Only the document
source is fake; the store is a real ``PostgreSQLStore``.

Marked ``integration``: needs a live PostgreSQL. Skipped if it is unreachable.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import pytest
from fakes.fetch import FAKE_BODY, FAKE_SOURCE, FAKE_STRATEGY, FAKE_TITLE, FakeSource, FakeStrategy
from sqlalchemy import create_engine, text

from agents.fetch.contracts import DocumentRef, FetchedDocument, ParsedText
from agents.fetch.registry import Registry
from agents.fetch.sources.base import LegalSource, _validate_source
from agents.fetch.strategies.base import FetchStrategy
from config.settings import get_settings
from core.content_hash import text_digest
from core.security import ADMIN, RequestPrincipal, principal_context
from plugins.relational_db.postgres import PostgreSQLStore
from tasks import fetch
from tasks.celery_app import app

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("eager_celery")]

_BASE = FakeSource.base_url
_SOURCE = FAKE_SOURCE
_TITLE = FAKE_TITLE
_BODY = FAKE_BODY


def _rows(source_url: str) -> list[dict[str, Any]]:
    """Return the ``legal_document`` rows with *source_url*, read with plain SQL."""
    engine = create_engine(get_settings().postgres_owner_url, future=True)
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT id, source_url, source, title, content, status, tenant_id "
                "FROM legal_document WHERE source_url = :u"
            ),
            {"u": source_url},
        ).all()
    engine.dispose()
    return [dict(r._mapping) for r in rows]


@pytest.fixture(autouse=True)
def registries(monkeypatch: pytest.MonkeyPatch) -> None:
    """Swap in local registries holding the shared fakes."""
    sources: Registry[type[LegalSource]] = Registry("sources", _validate_source)
    strategies: Registry[type[FetchStrategy]] = Registry("strategies")
    sources.register(_SOURCE)(FakeSource)
    strategies.register(FAKE_STRATEGY)(FakeStrategy)
    monkeypatch.setattr("agents.fetch.document_fetcher.SOURCES", sources)
    monkeypatch.setattr("agents.fetch.document_fetcher.STRATEGIES", strategies)


@pytest.fixture
def source_url(postgres_url: str) -> Iterator[str]:
    """Unique source URL; its document and audit rows are removed afterwards."""
    value = f"{_BASE}/{uuid.uuid4().hex}.txt"
    yield value
    # The app role cannot DELETE from rejected_document (append-only audit).
    engine = create_engine(get_settings().postgres_owner_url, future=True)
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM legal_document WHERE source_url = :u"), {"u": value})
        conn.execute(text("DELETE FROM rejected_document WHERE source_url = :u"), {"u": value})
    engine.dispose()


@pytest.fixture
def store(source_url: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[PostgreSQLStore]:
    """Real store that the task gets from ``_make_store``."""
    s = PostgreSQLStore()
    s.initialize()
    monkeypatch.setattr(fetch, "_store", None)
    monkeypatch.setattr(fetch, "_make_store", lambda: s)
    try:
        yield s
    finally:
        s.close()


def _run(source_url: str, tenant_id: str | None = None) -> Any:
    external_id = source_url.removeprefix(f"{_BASE}/")
    return app.tasks["fetch_document"].delay(_SOURCE, external_id, tenant_id=tenant_id).get()


def test_task_saves_fetched_document(store: PostgreSQLStore, source_url: str) -> None:
    result = _run(source_url, tenant_id="tenant-a")

    assert result["status"] == "saved"
    assert result["source_url"] == source_url
    rows = _rows(source_url)
    assert len(rows) == 1
    row = rows[0]
    assert row["id"] == result["document_id"]
    assert row["source_url"] == source_url
    assert row["source"] == _SOURCE
    assert row["title"] == _TITLE
    assert row["content"] == _BODY
    assert row["status"] == "needs_review"
    assert row["tenant_id"] == "tenant-a"


def test_second_fetch_updates_the_same_row(
    store: PostgreSQLStore, source_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = _run(source_url)
    with principal_context(RequestPrincipal("admin@example.com", ADMIN)):
        store.approve(first["document_id"], expected_hash=text_digest(_BODY))
    before = store.get_document(first["document_id"])
    monkeypatch.setattr(FakeStrategy, "read", lambda _self, _ref: b"Nowa wersja")
    monkeypatch.setattr("fakes.fetch.FAKE_FETCHED_AT", datetime(2026, 2, 1, tzinfo=UTC))

    second = _run(source_url)

    assert second == {**first, "status": "updated"}
    assert len(_rows(source_url)) == 1
    after = store.get_document(first["document_id"])
    assert before is not None
    assert after is not None
    assert before["status"] == "approved"
    assert after["content"] == "Nowa wersja"
    assert after["status"] == "needs_review"
    assert after["last_updated"] > before["last_updated"]


def test_task_skips_rejected_url(store: PostgreSQLStore, source_url: str) -> None:
    doc_id = store.save_document(
        {"title": "Do odrzucenia", "content": "Treść", "source": "test", "source_url": source_url}
    )
    with principal_context(RequestPrincipal("admin@example.com", ADMIN)):
        store.reject(doc_id)

    result = _run(source_url)

    assert result == {"status": "skipped", "source_url": source_url}
    assert _rows(source_url) == []
    assert FakeStrategy.reads == []


def test_task_skips_url_rejected_after_the_pre_check(
    store: PostgreSQLStore, source_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    doc_id = store.save_document(
        {"title": "Do odrzucenia", "content": "Treść", "source": "test", "source_url": source_url}
    )
    original_read = FakeStrategy.read

    def read_then_reject(self: FakeStrategy, ref: DocumentRef) -> bytes:
        # The network edge: an admin rejects the URL after the pre-check and before the save.
        with principal_context(RequestPrincipal("admin@example.com", ADMIN)):
            store.reject(doc_id)
        return original_read(self, ref)

    monkeypatch.setattr(FakeStrategy, "read", read_then_reject)

    result = _run(source_url)

    assert result == {"status": "skipped", "source_url": source_url}
    assert _rows(source_url) == []


def test_task_without_tenant_saves_shared_document(store: PostgreSQLStore, source_url: str) -> None:
    result = _run(source_url, tenant_id=None)

    assert result["status"] == "saved"
    rows = _rows(source_url)
    assert len(rows) == 1
    assert rows[0]["tenant_id"] is None


def _spy_payloads(monkeypatch: pytest.MonkeyPatch, extra: dict[str, Any]) -> list[dict[str, Any]]:
    """Record each payload ``_to_document`` builds; merge *extra* into it first."""
    payloads: list[dict[str, Any]] = []
    real = fetch._to_document

    def spy(ref: DocumentRef, fetched: FetchedDocument, parsed: ParsedText) -> dict[str, Any]:
        payload = {**real(ref, fetched, parsed), **extra}
        payloads.append(payload)
        return payload

    monkeypatch.setattr(fetch, "_to_document", spy)
    return payloads


def test_task_ingest_sends_no_status_and_stores_needs_review(
    store: PostgreSQLStore,
    source_url: str,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    payloads = _spy_payloads(monkeypatch, {})
    caplog.set_level(logging.WARNING)

    result = _run(source_url)

    assert result["status"] == "saved"
    assert len(payloads) == 1
    assert "status" not in payloads[0]
    rows = _rows(source_url)
    assert len(rows) == 1
    assert rows[0]["status"] == "needs_review"
    warnings = [r for r in caplog.records if r.levelno >= logging.WARNING]
    assert not [r for r in warnings if "status" in r.getMessage()]


def test_task_payload_with_approved_status_stores_needs_review(
    store: PostgreSQLStore, source_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _spy_payloads(monkeypatch, {"status": "approved"})

    result = _run(source_url)

    assert result["status"] == "saved"
    rows = _rows(source_url)
    assert len(rows) == 1
    assert rows[0]["status"] == "needs_review"

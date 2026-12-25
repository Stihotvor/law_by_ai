"""Celery task ``fetch_document``.

Unit tests: the store and the fetcher are mocked, so no database or network is needed.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
from celery.exceptions import Retry

from agents.fetch.contracts import DocumentMeta, DocumentRef, FetchedDocument, ParsedText
from agents.fetch.document_fetcher import DocumentFetcherAgent
from agents.fetch.errors import DocumentRejectedError, FetchTransportError
from agents.fetch.formats.base import FormatError
from core.documents import SavedDocument, SaveOutcome
from plugins.relational_db.postgres import StoreDocumentRejectedError
from tasks import fetch
from tasks.celery_app import app

SOURCE = "sejm_eli"
EID = "DU/2024/1"
URL = "https://api.sejm.gov.pl/eli/acts/DU/2024/1/text.html"
FETCHED_AT = datetime(2026, 1, 2, tzinfo=UTC)


SAVED = {"status": "saved", "document_id": "doc-1", "source_url": URL, "title": "Act 1"}


def _fetched(tenant_id: str | None = None) -> FetchedDocument:
    ref = DocumentRef(source=SOURCE, external_id=EID, url=URL)
    meta = DocumentMeta(ref=ref, title="Act 1", doc_type="Ustawa", extra={"k": "v"})
    return FetchedDocument(
        meta=meta,
        content=b"raw",
        content_type="text/plain",
        fetched_at=FETCHED_AT,
        tenant_id=tenant_id,
    )


@pytest.fixture(autouse=True)
def eager() -> Iterator[None]:
    old = (app.conf.task_always_eager, app.conf.task_eager_propagates)
    app.conf.task_always_eager = True
    app.conf.task_eager_propagates = True
    yield
    app.conf.task_always_eager, app.conf.task_eager_propagates = old


@pytest.fixture(autouse=True)
def reset_store(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(fetch, "_store", None)


@pytest.fixture(autouse=True)
def queued(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Ids for which the task queued an index run; no broker is needed."""
    ids: list[str] = []
    monkeypatch.setattr(fetch, "queue_document_index", lambda doc, tenant: ids.append(doc))
    return ids


@pytest.fixture
def store(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    mock = MagicMock()
    mock.upsert_document_by_source_url.return_value = SavedDocument("doc-1", SaveOutcome.NEW)
    monkeypatch.setattr(fetch, "_make_store", lambda: mock)
    return mock


@pytest.fixture
def agent(monkeypatch: pytest.MonkeyPatch) -> Iterator[MagicMock]:
    real = DocumentFetcherAgent()
    mock = MagicMock()
    mock.make_ref.side_effect = real.make_ref
    mock.fetch_document.return_value = _fetched()
    mock.parse_document.return_value = ParsedText(text="parsed text")
    monkeypatch.setattr(fetch, "_make_agent", lambda rejection: mock)
    yield mock
    real.close()


def _run(tenant_id: str | None = None, external_id: str = EID) -> Any:
    return app.tasks["fetch_document"].delay(SOURCE, external_id, tenant_id=tenant_id).get()


def test_task_is_registered() -> None:
    assert "tasks.fetch" in app.conf.include
    app.loader.import_default_modules()
    assert "fetch_document" in app.tasks


def test_eager_call_saves_one_document(store: MagicMock, agent: MagicMock) -> None:
    result = _run()

    assert result == SAVED
    store.upsert_document_by_source_url.assert_called_once()
    document = store.upsert_document_by_source_url.call_args.args[0]
    assert document["source_url"] == URL


@pytest.mark.parametrize(
    ("outcome", "indexed"), [(SaveOutcome.UPDATED, ["doc-1"]), (SaveOutcome.UNCHANGED, [])]
)
def test_known_url_reports_what_happened(
    store: MagicMock,
    agent: MagicMock,
    queued: list[str],
    outcome: SaveOutcome,
    indexed: list[str],
) -> None:
    store.upsert_document_by_source_url.return_value = SavedDocument("doc-1", outcome)

    assert _run() == {**SAVED, "status": outcome.value}
    assert queued == indexed


def test_saved_document_fields(store: MagicMock, agent: MagicMock) -> None:
    _run(tenant_id="t1")

    document, tenant = store.upsert_document_by_source_url.call_args.args
    assert tenant == "t1"
    assert document == {
        "title": "Act 1",
        "content": "parsed text",
        "source": SOURCE,
        "source_url": URL,
        "last_updated": FETCHED_AT,
        "metadata": {"k": "v"},
        "is_processed": False,
        "doc_type": "Ustawa",
    }


def test_scan_is_marked_in_the_metadata(store: MagicMock, agent: MagicMock) -> None:
    agent.parse_document.return_value = ParsedText(text="read by OCR", origin="scan")
    _run()

    document = store.upsert_document_by_source_url.call_args.args[0]
    assert document["content"] == "read by OCR"
    assert document["metadata"] == {"k": "v", "origin": "scan"}


def test_agent_gets_canonical_ref_tenant_and_parse_args(store: MagicMock, agent: MagicMock) -> None:
    _run(tenant_id="t1")

    ref = DocumentRef(source=SOURCE, external_id=EID, url=URL)
    agent.fetch_document.assert_called_once_with(SOURCE, ref, tenant_id="t1")
    agent.parse_document.assert_called_once_with(b"raw", URL, "text/plain")


def test_transport_error_schedules_a_retry_and_saves_nothing(
    store: MagicMock, agent: MagicMock
) -> None:
    agent.fetch_document.side_effect = FetchTransportError("down")

    with pytest.raises(Retry):
        _run()

    store.upsert_document_by_source_url.assert_not_called()
    agent.close.assert_called_once()


def test_rejected_document_is_skipped(store: MagicMock, agent: MagicMock) -> None:
    agent.fetch_document.side_effect = DocumentRejectedError("rejected")

    assert _run() == {"status": "skipped", "source_url": URL}
    store.upsert_document_by_source_url.assert_not_called()
    agent.parse_document.assert_not_called()
    agent.close.assert_called_once()


def test_parse_error_reaches_caller_and_saves_nothing(store: MagicMock, agent: MagicMock) -> None:
    agent.parse_document.side_effect = FormatError("bad format")

    with pytest.raises(FormatError):
        _run()

    store.upsert_document_by_source_url.assert_not_called()
    agent.close.assert_called_once()


def test_invalid_id_returns_invalid_and_fetches_nothing(store: MagicMock, agent: MagicMock) -> None:
    assert _run(external_id="du/2024/1") == {"status": "invalid", "external_id": "du/2024/1"}

    agent.fetch_document.assert_not_called()
    store.upsert_document_by_source_url.assert_not_called()


def test_unsupported_source_returns_unsupported_and_fetches_nothing(
    store: MagicMock, agent: MagicMock
) -> None:
    agent.make_ref.side_effect = NotImplementedError("no fetch by id")

    assert _run() == {"status": "unsupported", "external_id": EID}
    agent.fetch_document.assert_not_called()
    store.upsert_document_by_source_url.assert_not_called()
    agent.close.assert_called_once()


def test_save_error_reaches_caller(store: MagicMock, agent: MagicMock) -> None:
    error = RuntimeError("db down")
    store.upsert_document_by_source_url.side_effect = error

    with pytest.raises(RuntimeError) as caught:
        _run()

    assert caught.value is error
    agent.close.assert_called_once()


def test_agent_closed_after_success(store: MagicMock, agent: MagicMock) -> None:
    _run()

    agent.close.assert_called_once()


def test_close_error_keeps_saved_result(
    store: MagicMock, agent: MagicMock, caplog: pytest.LogCaptureFixture
) -> None:
    agent.close.side_effect = RuntimeError("close failed")

    with caplog.at_level(logging.WARNING, logger="tasks.fetch"):
        result = _run()

    assert result == SAVED
    store.upsert_document_by_source_url.assert_called_once()
    assert "fetch agent close failed" in caplog.text


def test_close_error_keeps_skipped_result(
    store: MagicMock, agent: MagicMock, caplog: pytest.LogCaptureFixture
) -> None:
    agent.fetch_document.side_effect = DocumentRejectedError("rejected")
    agent.close.side_effect = RuntimeError("close failed")

    with caplog.at_level(logging.WARNING, logger="tasks.fetch"):
        result = _run()

    assert result == {"status": "skipped", "source_url": URL}
    assert "fetch agent close failed" in caplog.text


def test_make_agent_uses_store_as_rejection_checker() -> None:
    checker = MagicMock()
    checker.is_rejected.return_value = True
    built = fetch._make_agent(checker)
    try:
        ref = DocumentRef(source=SOURCE, external_id=EID, url=URL)
        with pytest.raises(DocumentRejectedError):
            built.fetch_document(SOURCE, ref)
        checker.is_rejected.assert_called_once_with(URL)
    finally:
        built.close()


def test_make_store_is_built_once_without_db(monkeypatch: pytest.MonkeyPatch) -> None:
    created: list[object] = []

    class _Store:
        def __init__(self, **_: object) -> None:
            created.append(self)

    monkeypatch.setattr(fetch, "PostgreSQLStore", _Store)
    first = fetch._make_store()
    assert fetch._make_store() is first
    assert created == [first]


def test_no_comment_claims_store_migrates() -> None:
    lines = Path(fetch.__file__).read_text(encoding="utf-8").splitlines()
    migrat = [line for line in lines if "migrat" in line.lower()]

    assert migrat, "the module should say that workers never migrate"
    for line in migrat:
        assert "runs Alembic migrations" not in line
        assert "would migrate" not in line
        assert "store runs" not in line


def test_store_rejection_at_save_gives_skipped(store: MagicMock, agent: MagicMock) -> None:
    store.upsert_document_by_source_url.side_effect = StoreDocumentRejectedError("doc-1")

    assert _run() == {"status": "skipped", "source_url": URL}
    agent.close.assert_called_once()


def test_saved_document_is_queued_for_the_index(
    store: MagicMock, agent: MagicMock, queued: list[str]
) -> None:
    _run()
    assert queued == ["doc-1"]


@pytest.mark.parametrize(("header", "expected"), [("t-1", "t-1"), (None, None), (7, None)])
def test_index_message_carries_the_tenant_of_the_fetch(
    monkeypatch: pytest.MonkeyPatch, header: object, expected: str | None
) -> None:
    queue = MagicMock()
    monkeypatch.setattr(fetch, "queue_document_index", queue)
    task: Any = fetch.fetch_document
    task.push_request(headers={"tenant_id": header})
    try:
        fetch._queue_index("doc-1")
    finally:
        task.pop_request()
    queue.assert_called_once_with("doc-1", expected)


def test_rejected_document_is_not_queued_for_the_index(
    store: MagicMock, agent: MagicMock, queued: list[str]
) -> None:
    agent.fetch_document.side_effect = DocumentRejectedError(URL)
    _run()
    assert queued == []


def test_a_queue_error_does_not_fail_the_fetch(
    store: MagicMock,
    agent: MagicMock,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setattr(
        fetch, "queue_document_index", MagicMock(side_effect=ConnectionError("redis://:pw@h"))
    )
    with caplog.at_level(logging.WARNING, logger=fetch.__name__):
        result = _run()
    assert result["status"] == "saved"
    assert "index not queued for doc-1: ConnectionError" in caplog.text
    assert "pw" not in caplog.text

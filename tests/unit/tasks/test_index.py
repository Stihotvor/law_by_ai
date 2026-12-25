"""Celery tasks ``index_document`` and ``backfill_document_vectors`` with fake clients."""

from __future__ import annotations

import logging
from typing import Any
from unittest.mock import MagicMock

import pytest

from agents.document_indexer import DocumentChangedError, IndexResult
from core.embeddings import EmbeddingError
from core.security import tenant_context
from storage.advisory_lock import AdvisoryLockTimeout
from storage.qdrant import VectorStoreError
from tasks import celery_app, index


@pytest.fixture(autouse=True)
def no_clients(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(index, "_vectors", None)
    monkeypatch.setattr(index, "_embedder", None)


@pytest.fixture
def documents(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    store = MagicMock()
    monkeypatch.setattr(index.fetch, "_make_store", lambda: store)
    return store.chunk_store.return_value


def test_retry_options_are_exact() -> None:
    task: Any = index.index_document
    assert task.autoretry_for == (
        VectorStoreError,
        EmbeddingError,
        DocumentChangedError,
        AdvisoryLockTimeout,
    )
    assert task.retry_backoff is True
    assert task.retry_backoff_max == 600
    assert task.retry_jitter is True
    assert task.max_retries == 5


def test_index_document_runs_the_indexer(
    documents: MagicMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    indexer = MagicMock()
    indexer.return_value.index.return_value = IndexResult.INDEXED
    monkeypatch.setattr(index, "DocumentIndexer", indexer)
    monkeypatch.setattr(index, "QdrantStore", MagicMock())
    monkeypatch.setattr(index, "EmbeddingClient", MagicMock())

    assert index.index_document("d1") == "indexed"

    indexer.assert_called_once_with(documents, index._embedder, index._vectors)
    indexer.return_value.index.assert_called_once_with("d1")


def test_clients_are_built_once_and_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    qdrant, embedding = MagicMock(), MagicMock()
    monkeypatch.setattr(index, "QdrantStore", qdrant)
    monkeypatch.setattr(index, "EmbeddingClient", embedding)

    vectors, embedder = index._make_vectors(), index._make_embedder()
    assert index._make_vectors() is vectors
    assert index._make_embedder() is embedder
    qdrant.return_value.ensure_collection.assert_called_once_with()

    index._close_clients()
    qdrant.return_value.close.assert_called_once_with()
    embedding.return_value.close.assert_called_once_with()
    assert index._vectors is None
    assert index._embedder is None
    index._close_clients()  # nothing left to close
    qdrant.return_value.close.assert_called_once_with()


def test_a_close_error_is_logged_and_the_other_client_still_closes(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    vectors, embedder = MagicMock(), MagicMock()
    vectors.close.side_effect = RuntimeError("secret")
    monkeypatch.setattr(index, "_vectors", vectors)
    monkeypatch.setattr(index, "_embedder", embedder)
    index._close_clients()
    embedder.close.assert_called_once_with()
    assert "client close failed: RuntimeError" in caplog.text


def test_a_store_without_a_collection_is_closed_and_not_kept(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    qdrant = MagicMock()
    qdrant.return_value.ensure_collection.side_effect = VectorStoreError("ensure_collection", "x")
    monkeypatch.setattr(index, "QdrantStore", qdrant)
    with pytest.raises(VectorStoreError):
        index._make_vectors()
    qdrant.return_value.close.assert_called_once_with()
    assert index._vectors is None


def test_worker_start_ensures_the_collection_and_survives_an_error(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    qdrant = MagicMock()
    store = qdrant.return_value.__enter__.return_value
    monkeypatch.setattr(index, "QdrantStore", qdrant)
    index._ensure_collection()
    store.ensure_collection.assert_called_once_with()
    assert caplog.text == ""

    store.ensure_collection.side_effect = RuntimeError("no qdrant")
    index._ensure_collection()
    assert "vector collection not ready: no qdrant" in caplog.text


def test_backfill_queues_every_document_page_by_page(
    documents: MagicMock, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    pages = {"": ["a", "b"], "b": ["c"], "c": []}
    documents.document_ids.side_effect = lambda after, limit: pages[after]
    vectors = MagicMock()
    vectors.document_id_pages.return_value = [["a", "gone"], ["b"]]
    documents.missing.side_effect = lambda page: [i for i in page if i == "gone"]
    monkeypatch.setattr(index, "_vectors", vectors)
    queued: list[str] = []
    monkeypatch.setattr(index, "queue_document_index", queued.append)

    with caplog.at_level(logging.INFO, logger=index.__name__):
        assert index.backfill_document_vectors() == 4

    assert queued == ["a", "b", "c", "gone"]
    assert "vector backfill queued: 4" in caplog.text


def test_queue_document_index_sends_the_task_without_publish_retries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    send = MagicMock()
    monkeypatch.setattr(celery_app.app, "send_task", send)
    celery_app.queue_document_index("d1")
    send.assert_called_once_with(
        "index_document", args=["d1"], retry=False, ignore_result=True, headers=None
    )


def test_queue_document_index_names_the_tenant(monkeypatch: pytest.MonkeyPatch) -> None:
    send = MagicMock()
    monkeypatch.setattr(celery_app.app, "send_task", send)
    with tenant_context("t-ui"):
        celery_app.queue_document_index("d1")
        celery_app.queue_document_index("d1", "t-task")
    headers = [call.kwargs["headers"] for call in send.call_args_list]
    assert headers == [{"tenant_id": "t-ui"}, {"tenant_id": "t-task"}]


def test_backfill_runs_every_night() -> None:
    entry = celery_app.app.conf.beat_schedule["backfill-document-vectors"]
    assert entry["task"] == "backfill_document_vectors"
    assert (entry["schedule"].hour, entry["schedule"].minute) == ({3}, {30})
    assert "tasks.index" in celery_app.app.conf.include

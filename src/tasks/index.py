"""Celery tasks: keep the vectors in Qdrant in line with the documents in PostgreSQL.

``index_document`` runs after a fetch saved a document, after an approval and in the
backfill. It is safe to repeat. ``backfill_document_vectors`` queues it for every document:
once by hand after an upgrade, and every night, which also repairs a run that failed.
"""

from __future__ import annotations

import logging

from celery.signals import worker_process_shutdown, worker_ready

from agents.document_indexer import DocumentChangedError, DocumentIndexer
from core.embeddings import EmbeddingClient, EmbeddingError
from storage.advisory_lock import AdvisoryLockTimeout
from storage.qdrant import QdrantStore, VectorStoreError
from tasks import fetch
from tasks.celery_app import BACKFILL_VECTORS, INDEX_DOCUMENT, app, queue_document_index

_log = logging.getLogger(__name__)

# Every step can be repeated, so each of these is worth another try.
RETRIED_ERRORS = (VectorStoreError, EmbeddingError, DocumentChangedError, AdvisoryLockTimeout)
MAX_RETRIES = 5  # retries after the first try; about 10 minutes with the backoff below
RETRY_BACKOFF_MAX = 600  # seconds; caps the exponential wait between retries
PAGE = 500  # ids read per query in the backfill; bounds the memory of one page

# One set of clients per worker process, built on first use inside a task.
_vectors: QdrantStore | None = None
_embedder: EmbeddingClient | None = None


def _make_vectors() -> QdrantStore:
    """Return this process's vector store; its first call makes the collection if needed."""
    global _vectors
    if _vectors is None:
        store = QdrantStore()
        try:
            store.ensure_collection()
        except Exception:
            store.close()
            raise
        _vectors = store
    return _vectors


def _make_embedder() -> EmbeddingClient:
    """Return this process's embedding client."""
    global _embedder
    if _embedder is None:
        _embedder = EmbeddingClient()
    return _embedder


@worker_process_shutdown.connect
def _close_clients(**_: object) -> None:
    """Close this process's clients at child exit."""
    global _vectors, _embedder
    for client in (_vectors, _embedder):
        if client is not None:
            try:
                client.close()
            except Exception as exc:
                _log.warning("client close failed: %s", type(exc).__name__)
    _vectors = _embedder = None


@worker_ready.connect
def _ensure_collection(**_: object) -> None:
    """Make the collection when the worker starts; a failure is logged, and a task tries again."""
    # The parent process must not keep the client: its children get their own.
    try:
        with QdrantStore() as store:
            store.ensure_collection()
    except Exception as exc:
        _log.error("vector collection not ready: %s", exc)


@app.task(
    name=INDEX_DOCUMENT,
    autoretry_for=RETRIED_ERRORS,
    retry_backoff=True,
    retry_backoff_max=RETRY_BACKOFF_MAX,
    retry_jitter=True,
    max_retries=MAX_RETRIES,
)
def index_document(document_id: str) -> str:
    """Bring the vectors of one document in line with its row; return what was done."""
    documents = fetch._make_store().chunk_store()
    result = DocumentIndexer(documents, _make_embedder(), _make_vectors()).index(document_id)
    _log.info("document index done: %s %s", document_id, result.value)
    return result.value


@app.task(name=BACKFILL_VECTORS)
def backfill_document_vectors() -> int:
    """Queue ``index_document`` for every document and every lost one; return the count.

    A document with complete vectors costs two small writes and no embedding. A lost
    document has vectors but no row any more: its delete event did not reach Qdrant.
    """
    documents = fetch._make_store().chunk_store()
    queued = 0
    after = ""
    while ids := documents.document_ids(after=after, limit=PAGE):
        for document_id in ids:
            queue_document_index(document_id)
        queued += len(ids)
        after = ids[-1]
    for page in _make_vectors().document_id_pages(PAGE):
        lost = documents.missing(page)
        for document_id in lost:
            queue_document_index(document_id)
        queued += len(lost)
    _log.info("vector backfill queued: %d", queued)
    return queued

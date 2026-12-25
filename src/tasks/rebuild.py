"""Celery task: build the vectors of another embedding model, then switch to them.

The search and the other tasks keep the old collection until the switch. One run works for
about ``STEP_SECONDS`` and queues the next step, so other tasks get their turn. All progress
is in the marks on the points: a repeated step, or a new start after a failure, embeds only
what is missing.

The steps go through all documents again until one pass finds nothing to embed. Then the
alias moves. One last pass finds the documents that changed around the switch.
"""

from __future__ import annotations

import logging
import time

from agents.document_indexer import DocumentIndexer, IndexResult
from core.embeddings import EmbeddingClient, VectorSpace
from storage.qdrant import QdrantStore
from tasks import fetch
from tasks.celery_app import REBUILD_VECTORS, app
from tasks.index import MAX_RETRIES, PAGE, RETRIED_ERRORS, RETRY_BACKOFF_MAX

_log = logging.getLogger(__name__)

STEP_SECONDS = 60  # a step starts no new document after this time

_MAX_VECTOR_SIZE = 65535  # most numbers in one vector that Qdrant accepts


def _check(model: object, size: object, document_prefix: object) -> VectorSpace:
    if not (isinstance(model, str) and model.strip()):
        raise ValueError("model must not be empty")
    if isinstance(size, bool) or not isinstance(size, int) or not 1 <= size <= _MAX_VECTOR_SIZE:
        raise ValueError(f"vector_size must be 1 to {_MAX_VECTOR_SIZE}")
    if not isinstance(document_prefix, str):
        raise ValueError("document_prefix must be a text; an empty one means no prefix")
    return VectorSpace(model, size, document_prefix)


@app.task(
    name=REBUILD_VECTORS,
    autoretry_for=RETRIED_ERRORS,
    retry_backoff=True,
    retry_backoff_max=RETRY_BACKOFF_MAX,
    retry_jitter=True,
    max_retries=MAX_RETRIES,
)
def rebuild_document_vectors(
    model: str,
    vector_size: int,
    document_prefix: str,
    after: str = "",
    changed: int = 0,
    switched: bool = False,
) -> str:
    """Work on the rebuild for one step; return ``building``, ``switched`` or ``done``.

    Start it with *model*, *vector_size* and *document_prefix* only. The embedding server of
    the settings must serve the new model. The other arguments carry the pass from step to
    step: the last document id, the documents embedded in this pass, and whether the alias
    moved already.
    """
    space = _check(model, vector_size, document_prefix)
    documents = fetch._make_store().chunk_store()
    with QdrantStore(rebuild_for=space) as vectors, EmbeddingClient(space=space) as embedder:
        if not after:
            vectors.ensure_collection()
        indexer = DocumentIndexer(documents, embedder, vectors)
        stop = time.monotonic() + STEP_SECONDS
        while ids := documents.document_ids(after=after, limit=PAGE):
            for document_id in ids:
                changed += indexer.copy(document_id) is IndexResult.INDEXED
                after = document_id
                if time.monotonic() >= stop:
                    _next_step(space, after, changed, switched)
                    return "building"
        for page in vectors.document_id_pages(PAGE):
            for document_id in documents.missing(page):
                indexer.copy(document_id)
        if switched:
            _log.info("vector rebuild done: %s", model)
            return "done"
        if changed:
            _next_step(space, "", 0, False)
            return "building"
        before = vectors.make_live()
        _log.info("vector alias moved to the new collection; the old one is %s", before)
    _next_step(space, "", 0, True)
    return "switched"


def _next_step(space: VectorSpace, after: str, changed: int, switched: bool) -> None:
    args = [space.model, space.size, space.document_prefix, after, changed, switched]
    app.send_task(REBUILD_VECTORS, args=args, retry=False, ignore_result=True)

"""Document processor, part 2: make the vectors of a document match its stored row.

PostgreSQL is the source of truth, and Qdrant holds a copy. ``DocumentIndexer.index`` can
run at any time and any number of times: it reads the row and brings the vectors to the
same state. So the answer to "PostgreSQL has the change and Qdrant does not" is always to
run it again. ``is_processed`` is set last, so a run that stops half way stays pending.
"""

from __future__ import annotations

from collections.abc import Sequence
from contextlib import AbstractContextManager
from enum import StrEnum
from itertools import batched
from typing import Protocol

from agents.document_processor import DocumentProcessorAgent
from core.chunks import DocumentChunk, DocumentState, IndexableDocument
from core.security.tenant import SHARED
from storage.qdrant import QdrantStore, VectorPoint


class IndexResult(StrEnum):
    """What a run did."""

    INDEXED = "indexed"  # new chunks and vectors
    SYNCED = "synced"  # the vectors were there; only the facets were set
    REMOVED = "removed"  # the document is gone, and so are its vectors


class DocumentChangedError(RuntimeError):
    """The text changed during the run. The vectors can mix two texts: run again."""


class DocumentStorePort(Protocol):
    """The PostgreSQL side (``PostgresChunkStore``)."""

    def exclusive(self, document_id: str) -> AbstractContextManager[None]:
        """Let one run at a time work on the document, with the tenant of the document set."""
        ...

    def load(self, document_id: str) -> IndexableDocument | None:
        """Return the document with its text, or ``None``."""
        ...

    def state(self, document_id: str) -> DocumentState | None:
        """Return the values that the vectors copy, or ``None``."""
        ...

    def sync_facets(self, document_id: str) -> None:
        """Copy the facets of the document to its chunks."""
        ...

    def replace(self, document_id: str, chunks: Sequence[DocumentChunk]) -> None:
        """Store the chunks; raise ``LookupError`` when the document is gone."""
        ...

    def mark_processed(self, document_id: str, content_hash: str) -> bool:
        """Set the "is indexed" mark if the text is still the same."""
        ...


class EmbedderPort(Protocol):
    """Turns texts into vectors (``EmbeddingClient``)."""

    @property
    def batch_size(self) -> int:
        """Largest number of texts in one request."""
        ...

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        """Return one vector per text."""
        ...


def _point(chunk: DocumentChunk, vector: list[float]) -> VectorPoint:
    payload = {"document_id": chunk.document_id, "position": chunk.position}
    return VectorPoint(chunk_id=chunk.chunk_id, vector=vector, payload=payload)


class DocumentIndexer:
    """Brings chunks and vectors of one document in line with its row."""

    def __init__(
        self, documents: DocumentStorePort, embedder: EmbedderPort, vectors: QdrantStore
    ) -> None:
        self._documents = documents
        self._embedder = embedder
        self._vectors = vectors
        self._processor = DocumentProcessorAgent()

    def index(self, document_id: str) -> IndexResult:
        """Index one document; embed only when the stored text has no complete vectors.

        Raises ``DocumentChangedError`` and the errors of the stores and of the embedder.
        After any error a second run is safe.
        """
        with self._documents.exclusive(document_id):
            return self._index(document_id)

    def _index(self, document_id: str) -> IndexResult:
        found = self._documents.load(document_id)
        if found is None:
            return self._remove(document_id)
        if found.is_processed:
            return IndexResult.SYNCED if self._sync(document_id) else IndexResult.REMOVED
        chunks = self._processor.chunk(found.document)
        try:
            self._documents.replace(document_id, chunks)
        except LookupError:
            return self._remove(document_id)
        self._write_document(found, chunks)
        if not self._sync(document_id):
            return IndexResult.REMOVED
        if not self._documents.mark_processed(document_id, found.content_hash):
            raise DocumentChangedError(f"document changed during indexing: {document_id}")
        return IndexResult.INDEXED

    def copy(self, document_id: str) -> IndexResult:
        """Bring the vectors of a collection that is not live yet in line with the row.

        The live collection owns ``is_processed`` and the stored chunks, so this call does not
        touch them. The mark on the points tells what is done, so a repeat embeds nothing.
        """
        with self._documents.exclusive(document_id):
            found = self._documents.load(document_id)
            if found is None:
                return self._remove(document_id)
            done = self._vectors.has_document(document_id, found.content_hash)
            if not done:
                chunks = self._processor.chunk(found.document)
                self._write_document(found, chunks)
                # An empty text has no point that could hold the mark, so it is never "new".
                done = not chunks
            if not self._sync(document_id):
                return IndexResult.REMOVED
            return IndexResult.SYNCED if done else IndexResult.INDEXED

    def _write_document(self, found: IndexableDocument, chunks: Sequence[DocumentChunk]) -> None:
        document_id = str(found.document["id"])
        self._write_points(chunks, found.tenant_id)
        # A shorter text leaves points behind the last chunk.
        self._vectors.delete_document(document_id, from_position=len(chunks))
        self._vectors.set_document_hash(document_id, found.content_hash)

    def _remove(self, document_id: str) -> IndexResult:
        self._vectors.delete_document(document_id)
        return IndexResult.REMOVED

    def _write_points(self, chunks: Sequence[DocumentChunk], tenant_id: str | None) -> None:
        """Embed and write one batch at a time, so memory does not grow with the document.

        New points have no ``status``, so no status filter finds them before ``_sync``.
        """
        for batch in batched(chunks, self._embedder.batch_size, strict=False):
            vectors = self._embedder.embed_documents([chunk.text for chunk in batch])
            points = [_point(c, v) for c, v in zip(batch, vectors, strict=True)]
            self._vectors.upsert(points, tenant_id=SHARED if tenant_id is None else tenant_id)

    def _sync(self, document_id: str) -> bool:
        """Copy status and facets to the vectors and chunks; return ``False`` if it is gone.

        An approval or a delete can commit between the read and the write. So the state is
        read again after each write, until it is the one that was written.
        """
        state = self._documents.state(document_id)
        while state is not None:
            self._documents.sync_facets(document_id)
            self._vectors.set_document_facets(document_id, state.facets())
            latest = self._documents.state(document_id)
            if latest == state:
                return True
            state = latest
        self._vectors.delete_document(document_id)
        return False

"""PostgreSQL store of document chunks (table ``chunk``).

Chunks are derived data of one document. ``replace`` is for the document processor
only. Row level security hides a document of another tenant from it, so the caller
sets the tenant of the document (``tenant_context``). Without a tenant only shared
documents are found.
"""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import Engine, delete, insert, select
from sqlalchemy.orm import Session

from core.chunks import DocumentChunk
from data.models import Chunk, LegalDocument
from plugins.relational_db.search import search_vector, terms_of

__all__ = ["ChunkDocumentMissingError", "PostgresChunkStore"]

INSERT_BATCH = 200  # rows per INSERT; bounds the memory of one statement


class ChunkDocumentMissingError(LookupError):
    """The document of the chunks does not exist (any more)."""


def _row(chunk: DocumentChunk) -> dict[str, object]:
    return {
        "document_id": chunk.document_id,
        "position": chunk.position,
        "start_offset": chunk.start,
        "end_offset": chunk.end,
        "text": chunk.text,
        "source_url": chunk.source_url,
        "area": chunk.area,
        "jurisdiction": chunk.jurisdiction,
        "doc_type": chunk.doc_type,
        "doc_date": chunk.doc_date,
        "search_vector": search_vector(*terms_of("", chunk.text)),
    }


def _to_chunk(row: Chunk) -> DocumentChunk:
    return DocumentChunk(
        document_id=row.document_id,
        position=row.position,
        start=row.start_offset,
        end=row.end_offset,
        text=row.text,
        source_url=row.source_url,
        area=row.area,
        jurisdiction=row.jurisdiction,
        doc_type=row.doc_type,
        doc_date=row.doc_date,
    )


class PostgresChunkStore:
    """Chunk storage on PostgreSQL."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def replace(self, document_id: str, chunks: Sequence[DocumentChunk]) -> None:
        """Store *chunks* as the only chunks of *document_id*, in one transaction.

        The document row is locked first, so two calls for one document run one after the
        other and a delete waits. A missing document raises
        :class:`ChunkDocumentMissingError`. A chunk of another document raises
        ``ValueError``. Nothing is written then.
        """
        if any(chunk.document_id != document_id for chunk in chunks):
            raise ValueError("every chunk must belong to the document")
        lock = select(LegalDocument.id).where(LegalDocument.id == document_id).with_for_update()
        with Session(self._engine) as session, session.begin():
            if session.execute(lock).scalar_one_or_none() is None:
                raise ChunkDocumentMissingError(f"Document not found: {document_id}")
            session.execute(delete(Chunk).where(Chunk.document_id == document_id))
            for first in range(0, len(chunks), INSERT_BATCH):
                batch = [_row(chunk) for chunk in chunks[first : first + INSERT_BATCH]]
                session.execute(insert(Chunk).values(batch))

    def list_for_document(self, document_id: str) -> list[DocumentChunk]:
        """Return the chunks of one document in text order; ``[]`` when there are none."""
        stmt = select(Chunk).where(Chunk.document_id == document_id).order_by(Chunk.position)
        with Session(self._engine) as session:
            return [_to_chunk(row) for row in session.execute(stmt).scalars()]

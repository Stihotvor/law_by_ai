"""PostgreSQL side of the document processor: chunks and the "is indexed" mark.

Every call is for the document processor only. No call checks a tenant, because the
processor works on the documents of every tenant. A user request must not use this store.

``legal_document.is_processed`` is true when the chunks and the vectors of the stored text
are complete. A row with false is pending: a later run picks it up.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterator, Sequence
from contextlib import contextmanager

from sqlalchemy import Engine, delete, func, insert, literal_column, select, update
from sqlalchemy.orm import Session
from sqlalchemy.sql import ColumnElement

from core.chunks import DocumentChunk, DocumentState, IndexableDocument
from data.models import Chunk, LegalDocument
from plugins.relational_db.mappers import doc_to_dict
from plugins.relational_db.search import search_vector, terms_of
from storage.advisory_lock import advisory_lock

__all__ = ["ChunkDocumentMissingError", "PostgresChunkStore"]

INSERT_BATCH = 200  # rows per INSERT; bounds the memory of one statement
LOCK_WAIT_SECONDS = 5.0  # wait for another run on the same document; then the task retries


class ChunkDocumentMissingError(LookupError):
    """The document of the chunks does not exist (any more)."""


def _content_hash() -> ColumnElement[str]:
    """SHA-256 of the stored text as hex; the same text always gives the same value."""
    raw = func.convert_to(LegalDocument.content, literal_column("'UTF8'"))
    return func.encode(func.sha256(raw), literal_column("'hex'"))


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

    @contextmanager
    def exclusive(self, document_id: str) -> Iterator[None]:
        """Let one run at a time work on a document; the lock ends with the connection.

        It uses one connection of the pool for the whole block, outside a transaction.
        Raises ``AdvisoryLockTimeout`` when another run keeps the document.
        """
        digest = hashlib.sha256(f"document-index:{document_id}".encode()).digest()
        key = int.from_bytes(digest[:8], "big") >> 1  # a positive PostgreSQL bigint
        with self._engine.connect() as conn, advisory_lock(conn, key, LOCK_WAIT_SECONDS):
            yield

    def load(self, document_id: str) -> IndexableDocument | None:
        """Return the document with its text and a hash of the text; ``None`` if it is gone."""
        stmt = select(LegalDocument, _content_hash()).where(LegalDocument.id == document_id)
        with Session(self._engine) as session:
            found = session.execute(stmt).one_or_none()
            if found is None:
                return None
            row, content_hash = found
            return IndexableDocument(
                document=doc_to_dict(row),
                tenant_id=row.tenant_id,
                content_hash=content_hash,
                is_processed=row.is_processed,
            )

    def state(self, document_id: str) -> DocumentState | None:
        """Return the values that the vectors copy, without the text; ``None`` if it is gone."""
        stmt = select(LegalDocument.status, LegalDocument.metadata_).where(
            LegalDocument.id == document_id
        )
        with Session(self._engine) as session:
            found = session.execute(stmt).one_or_none()
        if found is None:
            return None
        status, raw = found
        metadata = raw if isinstance(raw, dict) else {}

        def facet(key: str) -> str | None:
            value = metadata.get(key)
            return value if isinstance(value, str) and value else None

        return DocumentState(
            status=status,
            area=facet("area"),
            jurisdiction=facet("jurisdiction"),
            doc_type=facet("doc_type"),
        )

    def mark_processed(self, document_id: str, content_hash: str) -> bool:
        """Set ``is_processed`` if the stored text still has *content_hash*; else ``False``."""
        stmt = (
            update(LegalDocument)
            .where(LegalDocument.id == document_id, _content_hash() == content_hash)
            .values(is_processed=True)
            .returning(LegalDocument.id)
            .execution_options(synchronize_session=False)
        )
        with Session(self._engine) as session, session.begin():
            return session.execute(stmt).scalar_one_or_none() is not None

    def missing(self, document_ids: Sequence[str]) -> list[str]:
        """Return the ids of *document_ids* that have no document, in the same order."""
        stmt = select(LegalDocument.id).where(LegalDocument.id.in_(document_ids))
        with Session(self._engine) as session:
            present = set(session.execute(stmt).scalars())
        return [document_id for document_id in document_ids if document_id not in present]

    def document_ids(self, *, after: str = "", limit: int = 500) -> list[str]:
        """Return up to *limit* document ids above *after*, in id order (all tenants)."""
        stmt = (
            select(LegalDocument.id)
            .where(LegalDocument.id > after)
            .order_by(LegalDocument.id)
            .limit(limit)
        )
        with Session(self._engine) as session:
            return list(session.execute(stmt).scalars())

"""PostgreSQL side of the document processor: chunks and the "is indexed" mark.

Every call is for the document processor only. A user request must not use this store.

Row level security hides a document of another tenant. So the calls for one document run
inside ``exclusive``, which sets the tenant of that document. ``document_ids`` and
``tenants`` see the documents of all tenants, but return ids only. The ``chunk`` table has
no row level security: a read of it joins ``legal_document``.

``legal_document.is_processed`` is true when the chunks and the vectors of the stored text
are complete. A row with false is pending: a later run picks it up.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterator, Sequence
from contextlib import contextmanager

from sqlalchemy import Engine, delete, func, insert, literal_column, select, text, update
from sqlalchemy.orm import Session
from sqlalchemy.sql import ColumnElement

from core.chunks import DocumentChunk, DocumentState, IndexableDocument
from core.security.tenant import tenant_context
from data.models import Chunk, LegalDocument
from plugins.relational_db.mappers import doc_to_dict
from plugins.relational_db.search import search_vector, terms_of
from storage.advisory_lock import advisory_lock

__all__ = ["ChunkDocumentMissingError", "PostgresChunkStore"]

INSERT_BATCH = 200  # rows per INSERT; bounds the memory of one statement
LOCK_WAIT_SECONDS = 5.0  # wait for another run on the same document; then the task retries

_IDS_SQL = text("SELECT public.document_ids_after(:after, :limit)")
_TENANTS_SQL = text("SELECT document_id, tenant FROM public.document_tenants(CAST(:ids AS text[]))")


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
        stmt = (
            select(Chunk)
            .join(LegalDocument, LegalDocument.id == Chunk.document_id)
            .where(Chunk.document_id == document_id)
            .order_by(Chunk.position)
        )
        with Session(self._engine) as session:
            return [_to_chunk(row) for row in session.execute(stmt).scalars()]

    @contextmanager
    def exclusive(self, document_id: str) -> Iterator[None]:
        """Let one run at a time work on a document, with the tenant of the document set.

        A document that is gone gets no tenant, so ``load`` returns ``None`` for it. The lock
        ends with the connection.

        It uses one connection of the pool for the whole block, outside a transaction.
        Raises ``AdvisoryLockTimeout`` when another run keeps the document.
        """
        digest = hashlib.sha256(f"document-index:{document_id}".encode()).digest()
        key = int.from_bytes(digest[:8], "big") >> 1  # a positive PostgreSQL bigint
        with (
            self._engine.connect() as conn,
            advisory_lock(conn, key, LOCK_WAIT_SECONDS),
            tenant_context(self.tenants([document_id]).get(document_id)),
        ):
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
        stmt = select(
            LegalDocument.status,
            LegalDocument.area,
            LegalDocument.jurisdiction,
            LegalDocument.doc_type,
        ).where(LegalDocument.id == document_id)
        with Session(self._engine) as session:
            found = session.execute(stmt).one_or_none()
        if found is None:
            return None
        status, area, jurisdiction, doc_type = found
        return DocumentState(status, area=area, jurisdiction=jurisdiction, doc_type=doc_type)

    def sync_facets(self, document_id: str) -> None:
        """Copy the facets of the document to its chunks, for example the area of an approval."""
        stmt = (
            update(Chunk)
            .where(Chunk.document_id == document_id, LegalDocument.id == Chunk.document_id)
            .values(
                area=LegalDocument.area,
                jurisdiction=LegalDocument.jurisdiction,
                doc_type=LegalDocument.doc_type,
            )
            .execution_options(synchronize_session=False)
        )
        with Session(self._engine) as session, session.begin():
            session.execute(stmt)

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
        """Return the ids of *document_ids* that have no document of any tenant, in order."""
        present = self.tenants(document_ids)
        return [document_id for document_id in document_ids if document_id not in present]

    def document_ids(self, *, after: str = "", limit: int = 500) -> list[str]:
        """Return up to *limit* document ids above *after*, in id order (all tenants)."""
        with Session(self._engine) as session:
            return list(session.execute(_IDS_SQL, {"after": after, "limit": limit}).scalars())

    def tenants(self, document_ids: Sequence[str]) -> dict[str, str | None]:
        """Return the tenant of each document that exists, of any tenant; ``None`` is shared."""
        with Session(self._engine) as session:
            found = session.execute(_TENANTS_SQL, {"ids": list(document_ids)})
            return {row.document_id: row.tenant for row in found}

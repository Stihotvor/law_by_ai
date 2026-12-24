"""PostgreSQL side of the hybrid search: text ranking, documents and quotes.

Every statement holds the tenant read rule (own and shared rows), with the tenant from the
tenant context, and runs under the statement timeout of the document search. A database
error becomes ``SearchSourceError`` with the SQLSTATE only, not chained.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from typing import Any

from sqlalchemy import Engine, Select, Text, func, select, tuple_
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from sqlalchemy.sql import ColumnElement

from core.documents import DocumentFilters
from core.polish_text import query_groups
from core.search.errors import SearchSourceError
from core.search.hybrid import FoundDocument
from data.models import Chunk, LegalDocument
from plugins.relational_db.facets import filter_predicates
from plugins.relational_db.postgres import (
    _readable_by,
    _resolve_tenant,
    _search_stmt,
    _set_statement_timeout,
    _sqlstate,
)
from plugins.relational_db.search import any_word_query

_log = logging.getLogger(__name__)

__all__ = ["PostgresSearchReader"]

# Characters of the text used as a quote when a document has no chunks yet; the size of a
# chunk (MAX_CHUNK_CHARS), so it fits citation.quote (4000).
FALLBACK_QUOTE_CHARS = 1200


def _document(row: Any) -> FoundDocument:
    return FoundDocument(
        document_id=row.id,
        title=row.title,
        source=row.source,
        source_url=row.source_url,
        last_updated=row.last_updated,
        area=row.area,
        jurisdiction=row.jurisdiction,
        doc_type=row.doc_type,
    )


def _best_chunk_stmt(
    document_ids: Sequence[str], groups: list[tuple[str, ...]], readable: ColumnElement[bool]
) -> Select[str, str]:
    """One chunk per document: the one with the highest rank for any query word."""
    rank = func.ts_rank(Chunk.search_vector, any_word_query(groups))
    return (
        select(Chunk.document_id, Chunk.text)
        .distinct(Chunk.document_id)
        .join(LegalDocument, LegalDocument.id == Chunk.document_id)
        .where(Chunk.document_id.in_(document_ids), readable)
        .order_by(Chunk.document_id, rank.desc(), Chunk.position)
    )


class PostgresSearchReader:
    """Reads for the hybrid search (port ``DocumentReader``)."""

    def __init__(self, engine: Engine, timeout_ms: int) -> None:
        self._engine = engine
        self._timeout_ms = timeout_ms

    @contextmanager
    def _session(self, operation: str) -> Iterator[Session]:
        try:
            with Session(self._engine) as session, session.begin():
                _set_statement_timeout(session, self._timeout_ms)
                yield session
        except SQLAlchemyError as exc:
            state = _sqlstate(exc)
            _log.warning("search read failed: operation=%s sqlstate=%s", operation, state)
            raise SearchSourceError(f"{operation} failed: sqlstate={state}") from None

    def text_ranking(self, query: str, filters: DocumentFilters, limit: int) -> list[str]:
        """Ids of the documents that hold every word of *query*, best rank first."""
        groups = query_groups(query)
        if not groups:
            return []
        stmt = _search_stmt(groups, _resolve_tenant(None), limit, filters)
        with self._session("text_ranking") as session:
            return list(session.execute(stmt.with_only_columns(LegalDocument.id)).scalars())

    def documents(
        self, document_ids: Sequence[str], filters: DocumentFilters
    ) -> dict[str, FoundDocument]:
        """Documents of *document_ids* that the tenant can read and that pass *filters*."""
        columns = (
            LegalDocument.id,
            LegalDocument.title,
            LegalDocument.source,
            LegalDocument.source_url,
            LegalDocument.last_updated,
            LegalDocument.area,
            LegalDocument.jurisdiction,
            LegalDocument.doc_type,
        )
        stmt = select(*columns).where(
            LegalDocument.id.in_(document_ids),
            _readable_by(_resolve_tenant(None)),
            *filter_predicates(filters),
        )
        with self._session("documents") as session:
            return {row.id: _document(row) for row in session.execute(stmt)}

    def quotes(self, positions: Mapping[str, int | None], query: str) -> dict[str, str]:
        """One quote per document of *positions*.

        It is the chunk at the position. Without a position, or when that chunk is gone, it
        is the chunk that fits the words best. A document with no chunks gives the start of
        its text. A document that is gone or not readable has no entry.
        """
        readable = _readable_by(_resolve_tenant(None))
        known = [(i, position) for i, position in positions.items() if position is not None]
        found: dict[str, str] = {}
        with self._session("quotes") as session:

            def add(stmt: Select[str, str]) -> None:
                found.update(session.execute(stmt).tuples().all())

            if known:
                add(
                    select(Chunk.document_id, Chunk.text)
                    .join(LegalDocument, LegalDocument.id == Chunk.document_id)
                    .where(tuple_(Chunk.document_id, Chunk.position).in_(known), readable)
                )
            groups = query_groups(query)
            if groups and (left := [i for i in positions if i not in found]):
                add(_best_chunk_stmt(left, groups, readable))
            if left := [i for i in positions if i not in found]:
                start = func.left(LegalDocument.content, FALLBACK_QUOTE_CHARS, type_=Text)
                add(select(LegalDocument.id, start).where(LegalDocument.id.in_(left), readable))
        return found

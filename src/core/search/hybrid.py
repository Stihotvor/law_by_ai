"""Hybrid search: full-text search and vector search, joined by rank.

Only approved documents that the current tenant can read are returned. PostgreSQL has the
last word: each candidate of the vector store is read again from PostgreSQL with the same
rules, so an old vector cannot show a rejected document or a document of another tenant.

There is no rerank step. It waits for the evaluation of the rerank model.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Protocol

from core.documents import DocumentFilters
from core.observability.telemetry import set_attributes, span
from core.polish_text import query_groups
from core.search.errors import SearchSourceError, SearchUnavailableError
from core.search.question_language import Language, language_of
from core.search.ranking import fuse, score_of
from core.security.tenant import get_current_tenant
from data.models import DocumentStatus

_log = logging.getLogger(__name__)

TEXT_SOURCE = "text"
VECTOR_SOURCE = "vector"

# Longest query; matches MAX_QUESTION_CHARS of core.answers, so a question can be searched.
MAX_QUERY_CHARS = 4000
# Most hits of one search; at most one citation per hit, and an answer holds 100 (core.answers).
MAX_LIMIT = 50
TEXT_CANDIDATES = 50  # documents taken from the full-text ranking before fusion
VECTOR_CANDIDATES = 100  # chunks taken from the vector store; its own maximum


@dataclass(frozen=True)
class FoundDocument:
    """The fields of an approved document that a result shows."""

    document_id: str
    title: str
    source: str
    source_url: str
    last_updated: datetime
    area: str | None = None
    jurisdiction: str | None = None
    doc_type: str | None = None


@dataclass(frozen=True)
class VectorMatch:
    """A chunk near the query. ``similarity`` is the cosine, -1 to 1."""

    document_id: str
    position: int
    similarity: float


@dataclass(frozen=True)
class SearchHit:
    """One document with its best quote and a provisional score, 0 to 1."""

    document: FoundDocument
    quote: str
    score: float


@dataclass(frozen=True)
class SearchResult:
    """Hits, best first, and the sources that failed (``text``, ``vector``).

    ``weak``: no hit is close to the question, so the hits may not answer it.
    """

    hits: tuple[SearchHit, ...]
    unavailable: frozenset[str] = frozenset()
    weak: bool = False


class DocumentReader(Protocol):
    """The PostgreSQL side. The tenant comes from the tenant context.

    Every method raises ``SearchSourceError`` when PostgreSQL cannot answer.
    """

    def text_ranking(self, query: str, filters: DocumentFilters, limit: int) -> list[str]:
        """Return the ids of matching documents, best first."""
        ...

    def documents(
        self, document_ids: Sequence[str], filters: DocumentFilters
    ) -> dict[str, FoundDocument]:
        """Return the documents of *document_ids* that are readable and pass *filters*."""
        ...

    def quotes(self, positions: Mapping[str, int | None], query: str) -> dict[str, str]:
        """Return one quote per document: the chunk at the position, else the best chunk."""
        ...


class QueryEmbedder(Protocol):
    """Turns the query into a vector (``EmbeddingClient``)."""

    def embed_query(self, query: str) -> list[float]:
        """Return the vector of *query*; raise ``SearchSourceError`` on failure."""
        ...


class VectorIndex(Protocol):
    """The vector store (``QdrantStore``). The tenant comes from the tenant context."""

    def nearest(
        self, vector: Sequence[float], *, limit: int, facets: Mapping[str, str]
    ) -> list[VectorMatch]:
        """Return the nearest chunks, best first; raise ``SearchSourceError`` on failure."""
        ...


def _facets(filters: DocumentFilters) -> dict[str, str]:
    values = {
        "status": filters.status,
        "area": filters.area,
        "jurisdiction": filters.jurisdiction,
        "type": filters.doc_type,
    }
    return {key: value for key, value in values.items() if value is not None}


def _check(query: object, limit: object) -> None:
    if not isinstance(query, str) or not query.strip():
        raise ValueError("query must not be blank")
    if len(query) > MAX_QUERY_CHARS or "\x00" in query:
        raise ValueError("query is invalid")
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= MAX_LIMIT:
        raise ValueError(f"limit must be 1 to {MAX_LIMIT}")


class HybridSearch:
    """Searches the approved documents that the current tenant can read."""

    def __init__(
        self,
        reader: DocumentReader,
        embedder: QueryEmbedder,
        vectors: VectorIndex,
        min_similarity: float,
        *,
        foreign_min_similarity: float,
        weak_similarity: float = 0.0,
    ) -> None:
        """*min_similarity* cuts weak vector matches: every query has a nearest vector.

        *foreign_min_similarity* is the similarity that scores 0.5 for a question that is not
        Polish (``core.search.ranking.score_of``). A Polish question with no hit at least
        *weak_similarity* near gives a ``weak`` result; 0 turns the mark off.
        """
        self._reader = reader
        self._embedder = embedder
        self._vectors = vectors
        self._min_similarity = min_similarity
        self._foreign_min_similarity = foreign_min_similarity
        self._weak_similarity = weak_similarity

    def search(
        self, query: str, *, filters: DocumentFilters | None = None, limit: int = 10
    ) -> SearchResult:
        """Return the best documents for *query*, one hit per document.

        The status filter is always ``approved``. A query with no words gives no hits. When
        one source is down, the other one answers and ``unavailable`` names the first.
        Raises ``ValueError`` for a bad argument and ``SearchUnavailableError`` when both
        sources are down or PostgreSQL cannot read the documents.
        """
        _check(query, limit)
        with span("search", {"tenant_id": get_current_tenant()}) as current:
            result = self._search(query, filters, limit)
            set_attributes(
                current,
                {
                    "search.hits": len(result.hits),
                    "search.sources_down": ",".join(sorted(result.unavailable)) or None,
                },
            )
        return result

    def _search(self, query: str, filters: DocumentFilters | None, limit: int) -> SearchResult:
        if not query_groups(query):
            return SearchResult(())
        approved = replace(filters or DocumentFilters(), status=DocumentStatus.APPROVED.value)
        down: set[str] = set()
        texts = self._text(query, approved, down)
        best = self._nearest(query, approved, down)
        if len(down) == 2:
            raise SearchUnavailableError("full-text search and vector search are down")
        try:
            hits = self._hits(query, approved, fuse(texts, list(best)), best, limit)
        except SearchSourceError as exc:
            _log.error("search documents not readable: %s", type(exc).__name__)
            raise SearchUnavailableError("the documents cannot be read") from None
        weak = VECTOR_SOURCE not in down and self._is_weak(query, hits, best)
        return SearchResult(hits, frozenset(down), weak)

    def _is_weak(
        self, query: str, hits: tuple[SearchHit, ...], best: dict[str, VectorMatch]
    ) -> bool:
        """Only hits count: a vector of a document the reader cannot see says nothing.

        A foreign question has its own limit (``core.search.ranking.score_of``).
        """
        if not hits or language_of(query) is Language.FOREIGN:
            return False
        near = (best.get(hit.document.document_id) for hit in hits)
        return max((m.similarity for m in near if m), default=0.0) < self._weak_similarity

    def _text(self, query: str, filters: DocumentFilters, down: set[str]) -> list[str]:
        try:
            return self._reader.text_ranking(query, filters, TEXT_CANDIDATES)
        except SearchSourceError as exc:
            _log.warning("full-text search is down: %s", type(exc).__name__)
            down.add(TEXT_SOURCE)
            return []

    def _nearest(
        self, query: str, filters: DocumentFilters, down: set[str]
    ) -> dict[str, VectorMatch]:
        """Return the best chunk of each near document, best document first."""
        try:
            vector = self._embedder.embed_query(query)
            found = self._vectors.nearest(vector, limit=VECTOR_CANDIDATES, facets=_facets(filters))
        except SearchSourceError as exc:
            _log.warning("vector search is down: %s", type(exc).__name__)
            down.add(VECTOR_SOURCE)
            return {}
        best: dict[str, VectorMatch] = {}
        for match in found:
            if match.similarity >= self._min_similarity:
                best.setdefault(match.document_id, match)
        return best

    def _hits(
        self,
        query: str,
        filters: DocumentFilters,
        ranked: list[str],
        best: dict[str, VectorMatch],
        limit: int,
    ) -> tuple[SearchHit, ...]:
        if not ranked:
            return ()
        documents = self._reader.documents(ranked, filters)
        kept = [document_id for document_id in ranked if document_id in documents][:limit]
        if not kept:
            return ()
        positions = {i: best[i].position if i in best else None for i in kept}
        quotes = self._reader.quotes(positions, query)
        return tuple(
            SearchHit(
                documents[i],
                quotes[i],
                score_of(
                    query,
                    quotes[i],
                    best[i].similarity if i in best else None,
                    self._foreign_min_similarity,
                ),
            )
            for i in kept
            if i in quotes  # deleted between the two reads
        )

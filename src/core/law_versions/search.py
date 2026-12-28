"""Search for the wording of a law on a given day (ADR-0020).

Each distinct wording of an article has its own vectors. The vector store only proposes
wordings; PostgreSQL decides which of them are in force on the day.
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Protocol

from core.law_versions.build import ArticleVersion

__all__ = ["InForce", "LawHit", "LawWordingSearch", "Wording", "WordingMatch", "content_hash"]

# Longest question; the limit of the document search (MAX_QUERY_CHARS of core.search.hybrid).
MAX_QUERY_CHARS = 4000
# Most articles of one answer; the limit of the document search (MAX_LIMIT).
MAX_LIMIT = 50
# Pieces taken from the vector store before the date filter; its own maximum.
CANDIDATES = 100


def content_hash(text: str) -> str:
    """The identity of a wording inside its article."""
    return hashlib.sha256(text.encode()).hexdigest()


@dataclass(frozen=True)
class Wording:
    """One distinct wording of an article."""

    law_key: str
    article: str
    text: str

    @property
    def content_hash(self) -> str:
        return content_hash(self.text)


@dataclass(frozen=True)
class WordingMatch:
    """A piece of a wording near the query. ``similarity`` is the cosine, -1 to 1."""

    law_key: str
    article: str
    content_hash: str
    similarity: float


@dataclass(frozen=True)
class InForce:
    """The wording of an article on the day, with the last day its build covers."""

    law_key: str
    version: ArticleVersion
    known_until: date


@dataclass(frozen=True)
class LawHit:
    """An article whose wording on the day is near the query.

    ``version.status`` says how far to trust the wording: never show ``review`` as certain.
    """

    law_key: str
    version: ArticleVersion
    known_until: date
    similarity: float


class QueryEmbedder(Protocol):
    def embed_query(self, query: str) -> list[float]: ...


class WordingIndex(Protocol):
    def nearest(self, vector: Sequence[float], *, limit: int) -> list[WordingMatch]:
        """Return the nearest pieces, best first."""
        ...


class VersionReader(Protocol):
    def in_force(self, articles: Sequence[tuple[str, str]], on: date) -> list[InForce]:
        """The wording on *on* of each ``(law_key, article)`` that the newest build covers."""
        ...


class LawWordingSearch:
    def __init__(
        self,
        versions: VersionReader,
        embedder: QueryEmbedder,
        vectors: WordingIndex,
        min_similarity: float,
    ) -> None:
        self._versions = versions
        self._embedder = embedder
        self._vectors = vectors
        self._min_similarity = min_similarity

    def search(self, query: str, on: date, *, limit: int = 10) -> list[LawHit]:
        """The articles nearest to *query* as they read on *on*, best first.

        An article is a hit only when the wording that matched is the one in force: a match
        on an older or later wording gives nothing. A day that no build covers gives
        nothing. The errors of the embedder and of the stores pass through.
        """
        if not query.strip() or len(query) > MAX_QUERY_CHARS or "\x00" in query:
            raise ValueError("query is invalid")
        if not 1 <= limit <= MAX_LIMIT:
            raise ValueError(f"limit must be 1 to {MAX_LIMIT}")
        vector = self._embedder.embed_query(query)
        matches = [
            match
            for match in self._vectors.nearest(vector, limit=CANDIDATES)
            if match.similarity >= self._min_similarity
        ]
        if not matches:
            return []
        articles = list(dict.fromkeys((m.law_key, m.article) for m in matches))
        current = {
            (row.law_key, row.version.article, content_hash(row.version.text)): row
            for row in self._versions.in_force(articles, on)
            if row.version.text is not None
        }
        hits: dict[tuple[str, str], LawHit] = {}
        for match in matches:  # best first, so the first piece of an article wins
            row = current.get((match.law_key, match.article, match.content_hash))
            if row:
                hits.setdefault(
                    (match.law_key, match.article),
                    LawHit(row.law_key, row.version, row.known_until, match.similarity),
                )
        return list(hits.values())[:limit]

    def read(self, articles: Sequence[tuple[str, str]], on: date) -> list[InForce]:
        """The wording on *on* of each ``(law_key, article)`` that the newest build covers."""
        return self._versions.in_force(articles, on)

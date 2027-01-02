"""Cited answers from the document search: search, decide, save.

An answer holds quotes of approved documents with a confidence. No language model writes
text here. The confidence is the provisional score of the search (``core.search.ranking``).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Protocol

from core.answers import MAX_LABEL_LENGTH, AnswerStore, StoredAnswer
from core.citations import Answer, NoReliableAnswer, ScoredHit, decide
from core.documents import DocumentFilters
from core.notices import WEAK_MATCH_NOTICE
from core.search.article_label import article_label
from core.search.hybrid import SearchHit, SearchResult


class DocumentSearch(Protocol):
    """The search (``HybridSearch``). The tenant comes from the tenant context."""

    def search(
        self, query: str, *, filters: DocumentFilters | None = None, limit: int = 10
    ) -> SearchResult:
        """Return hits, best first; raise ``ValueError`` or ``SearchUnavailableError``."""
        ...


@dataclass(frozen=True)
class CitedAnswer:
    """The decision and the search result it was made from."""

    result: Answer | NoReliableAnswer
    found: SearchResult


def _label(title: str) -> str:
    """Return the title, cut to the size of the citation label."""
    if len(title) <= MAX_LABEL_LENGTH:
        return title
    return title[: MAX_LABEL_LENGTH - 1].rstrip() + "…"


def _scored(hit: SearchHit, article: str | None) -> ScoredHit:
    return ScoredHit(
        source_url=hit.document.source_url,
        quote=hit.quote,
        retrieval_score=hit.score,
        rerank_score=None,
        law=_label(hit.document.title),
        article=article,
        document_id=hit.document.document_id,
    )


class CitedAnswerService:
    """Answers a question with quotes, or refuses."""

    def __init__(
        self,
        search: DocumentSearch,
        store: AnswerStore,
        min_confidence: float,
        texts: Callable[[str], str | None] | None = None,
    ) -> None:
        """*texts* gives the text of a readable document, to name the article of a quote."""
        self._texts = texts
        self._search = search
        self._store = store
        self._min_confidence = min_confidence

    def evaluate(
        self, question: str, *, filters: DocumentFilters | None = None, limit: int = 10
    ) -> CitedAnswer:
        """Search and decide; save nothing.

        A ``weak`` answer says so in its notice, so the saved history says it too.
        Raises ``ValueError`` for a bad question or limit and ``SearchUnavailableError`` when
        every source is down. When one source is down, ``found.unavailable`` names it.
        """
        found = self._search.search(question, filters=filters, limit=limit)
        scored = [_scored(hit, self._article(hit)) for hit in found.hits]
        result = decide(scored, self._min_confidence)
        if found.weak and isinstance(result, Answer):
            result = replace(result, notice=f"{WEAK_MATCH_NOTICE} {result.notice}")
        return CitedAnswer(result, found)

    def _article(self, hit: SearchHit) -> str | None:
        text = self._texts(hit.document.document_id) if self._texts else None
        return article_label(text, hit.quote) if text else None

    def save(self, user_id: str, question: str, answer: CitedAnswer) -> StoredAnswer:
        """Save the answer or the refusal for the current tenant and *user_id*.

        Raises ``AnswerStoreError``, ``PrincipalRequiredError`` (no tenant) or ``ValueError``.
        """
        return self._store.save(user_id, question, answer.result)

    def answer(
        self, user_id: str, question: str, *, filters: DocumentFilters | None = None
    ) -> StoredAnswer:
        """Evaluate and save in one call."""
        return self.save(user_id, question, self.evaluate(question, filters=filters))

"""``HybridSearch`` with fake sources: fusion, filters, failures and limits."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any

import pytest

from core.documents import DocumentFilters
from core.search.errors import SearchSourceError, SearchUnavailableError
from core.search.hybrid import (
    MAX_LIMIT,
    MAX_QUERY_CHARS,
    FoundDocument,
    HybridSearch,
    VectorMatch,
)

WHEN = datetime(2026, 1, 1, tzinfo=UTC)


class Reader:
    def __init__(self, texts: Sequence[str] = (), readable: Sequence[str] = "abcdefgh") -> None:
        self.texts = list(texts)
        self.readable = set(readable)
        self.gone: set[str] = set()
        self.fail: set[str] = set()
        self.filters: list[DocumentFilters] = []
        self.positions: dict[str, int | None] = {}

    def _check(self, name: str) -> None:
        if name in self.fail:
            raise SearchSourceError("secret detail")

    def text_ranking(self, query: str, filters: DocumentFilters, limit: int) -> list[str]:
        self._check("text")
        self.filters.append(filters)
        return self.texts[:limit]

    def documents(
        self, document_ids: Sequence[str], filters: DocumentFilters
    ) -> dict[str, FoundDocument]:
        self._check("documents")
        self.filters.append(filters)
        return {
            i: FoundDocument(i, f"Title {i}", "src", f"https://example.org/{i}", WHEN)
            for i in document_ids
            if i in self.readable
        }

    def quotes(self, positions: Mapping[str, int | None], query: str) -> dict[str, str]:
        self._check("quotes")
        self.positions = dict(positions)
        return {i: f"wniosek {i}" for i in positions if i not in self.gone}


class Vectors:
    """Embedder and index in one."""

    def __init__(self, *matches: tuple[str, int, float]) -> None:
        self.matches = [VectorMatch(*m) for m in matches]
        self.fail = False
        self.facets: Mapping[str, str] = {}
        self.queries: list[str] = []

    def embed_query(self, query: str) -> list[float]:
        self.queries.append(query)
        if self.fail:
            raise SearchSourceError("down")
        return [1.0]

    def nearest(
        self, vector: Sequence[float], *, limit: int, facets: Mapping[str, str]
    ) -> list[VectorMatch]:
        self.facets = facets
        return self.matches[:limit]


def _search(reader: Reader, vectors: Vectors) -> HybridSearch:
    return HybridSearch(reader, vectors, vectors, min_similarity=0.3, foreign_min_similarity=0.72)


def test_hits_of_both_sources_are_fused_with_one_hit_per_document() -> None:
    reader = Reader(["a", "b"])
    vectors = Vectors(("b", 4, 0.8), ("b", 1, 0.7), ("c", 0, 0.6))
    result = _search(reader, vectors).search("wniosek")

    assert [h.document.document_id for h in result.hits] == ["b", "a", "c"]
    assert reader.positions == {"b": 4, "a": None, "c": 0}
    assert [h.score for h in result.hits] == pytest.approx([0.9, 1.0, 0.8])
    assert result.hits[0].quote == "wniosek b"
    assert result.unavailable == frozenset()


def test_a_weak_vector_match_is_no_hit() -> None:
    result = _search(Reader(), Vectors(("a", 0, 0.29), ("b", 0, 0.3))).search("wniosek")
    assert [h.document.document_id for h in result.hits] == ["b"]


def test_status_is_always_approved_and_filters_reach_both_sources() -> None:
    reader, vectors = Reader(["a"]), Vectors()
    filters = DocumentFilters(
        area="family", jurisdiction="PL", doc_type="Ustawa", status="needs_review"
    )
    _search(reader, vectors).search("wniosek", filters=filters)
    assert vectors.facets == {
        "status": "approved",
        "area": "family",
        "jurisdiction": "PL",
        "type": "Ustawa",
    }
    assert {f.status for f in reader.filters} == {"approved"}
    assert {f.area for f in reader.filters} == {"family"}


def test_a_stale_vector_of_an_unreadable_document_gives_no_hit_and_uses_no_place() -> None:
    reader = Reader(readable="b")
    result = _search(reader, Vectors(("a", 0, 0.9), ("b", 0, 0.8))).search("wniosek", limit=1)
    assert [h.document.document_id for h in result.hits] == ["b"]


def test_limit_cuts_after_the_fusion() -> None:
    result = _search(Reader(["a", "b", "c"]), Vectors()).search("wniosek", limit=2)
    assert len(result.hits) == 2


@pytest.mark.parametrize("readable", ["", "a"])
def test_no_readable_or_no_quoted_document_gives_no_hits(readable: str) -> None:
    reader = Reader(["a"], readable=readable)
    reader.gone = {"a"}
    assert _search(reader, Vectors()).search("wniosek").hits == ()


def test_no_match_gives_an_empty_result() -> None:
    result = _search(Reader(), Vectors()).search("wniosek")
    assert (result.hits, result.unavailable) == ((), frozenset())


def test_a_query_with_no_words_asks_no_source() -> None:
    reader, vectors = Reader(["a"]), Vectors(("a", 0, 0.9))
    assert _search(reader, vectors).search("?!").hits == ()
    assert reader.filters == []
    assert vectors.queries == []


def test_vector_search_down_leaves_the_text_hits(caplog: pytest.LogCaptureFixture) -> None:
    vectors = Vectors()
    vectors.fail = True
    result = _search(Reader(["a"]), vectors).search("wniosek")
    assert [h.document.document_id for h in result.hits] == ["a"]
    assert result.unavailable == {"vector"}
    assert "wniosek" not in caplog.text


def test_text_search_down_leaves_the_vector_hits(caplog: pytest.LogCaptureFixture) -> None:
    reader = Reader(["a"])
    reader.fail = {"text"}
    result = _search(reader, Vectors(("b", 0, 0.9))).search("wniosek")
    assert [h.document.document_id for h in result.hits] == ["b"]
    assert result.unavailable == {"text"}
    assert "secret" not in caplog.text


def test_both_sources_down_is_an_error() -> None:
    reader, vectors = Reader(), Vectors()
    reader.fail, vectors.fail = {"text"}, True
    with pytest.raises(SearchUnavailableError):
        _search(reader, vectors).search("wniosek")


@pytest.mark.parametrize("step", ["documents", "quotes"])
def test_unreadable_documents_are_an_error_not_an_empty_result(step: str) -> None:
    reader = Reader(["a"])
    reader.fail = {step}
    with pytest.raises(SearchUnavailableError) as info:
        _search(reader, Vectors()).search("wniosek")
    assert "secret" not in str(info.value)
    assert info.value.__cause__ is None


@pytest.mark.parametrize("query", ["", "  ", None, "a\x00b", "a" * (MAX_QUERY_CHARS + 1)])
def test_bad_query_is_refused(query: Any) -> None:
    with pytest.raises(ValueError, match="query"):
        _search(Reader(), Vectors()).search(query)


@pytest.mark.parametrize("limit", [0, MAX_LIMIT + 1, True, "5"])
def test_bad_limit_is_refused(limit: Any) -> None:
    with pytest.raises(ValueError, match="limit"):
        _search(Reader(), Vectors()).search("wniosek", limit=limit)


@pytest.mark.parametrize(("similarity", "score"), [(0.8, 0.58), (0.6, 0.38)])
def test_an_english_question_is_scored_by_its_vector_match(similarity: float, score: float) -> None:
    result = _search(Reader([]), Vectors(("a", 0, similarity))).search("how much is it")

    assert [h.score for h in result.hits] == pytest.approx([score])


def _weak(query: str, *matches: tuple[str, int, float], texts: Sequence[str] = ()) -> bool:
    vectors = Vectors(*matches)
    search = HybridSearch(
        Reader(texts), vectors, vectors, 0.3, foreign_min_similarity=0.72, weak_similarity=0.75
    )
    return search.search(query).weak


@pytest.mark.parametrize(("similarity", "weak"), [(0.74, True), (0.75, False)])
def test_a_polish_question_with_no_close_match_is_weak(similarity: float, weak: bool) -> None:
    assert _weak("Jak zdobyć uprawnienia myśliwskie?", ("a", 0, similarity)) is weak


def test_one_close_document_is_enough() -> None:
    assert not _weak("wniosek", ("a", 0, 0.6), ("b", 0, 0.8))


def test_a_text_hit_with_no_near_vector_is_weak() -> None:
    assert _weak("wniosek", texts=["a"])


def test_a_close_document_that_the_reader_cannot_see_does_not_count() -> None:
    assert _weak("wniosek", ("z", 0, 0.9), ("a", 0, 0.6))


@pytest.mark.parametrize("query", ["How do I get a hunting licence?", "Як отримати паспорт?"])
def test_a_foreign_question_is_not_marked(query: str) -> None:
    assert not _weak(query, ("a", 0, 0.6))


def test_no_hits_or_no_vector_search_is_not_weak() -> None:
    assert not _weak("wniosek")
    vectors = Vectors()
    vectors.fail = True
    search = HybridSearch(
        Reader(["a"]), vectors, vectors, 0.3, foreign_min_similarity=0.72, weak_similarity=0.75
    )
    assert not search.search("wniosek").weak


def test_the_mark_is_off_by_default() -> None:
    assert not _search(Reader(), Vectors(("a", 0, 0.4))).search("wniosek").weak

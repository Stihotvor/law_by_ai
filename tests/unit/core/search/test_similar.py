"""Similar documents: PostgreSQL has the last word, and the order is that of the vectors."""

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any

from core.documents import DocumentFilters
from core.search.hybrid import FoundDocument, VectorMatch
from core.search.similar import MAX_SIMILAR, similar_documents

WHEN = datetime(2026, 1, 2, tzinfo=UTC)


class Vectors:
    def __init__(self, ids: list[str]) -> None:
        self.ids = ids
        self.calls: list[tuple[str, int, Mapping[str, str]]] = []

    def similar(
        self, document_id: str, *, limit: int, facets: Mapping[str, str]
    ) -> list[VectorMatch]:
        self.calls.append((document_id, limit, facets))
        return [VectorMatch(i, 0, 0.5) for i in self.ids]


class Reader:
    def __init__(self, readable: set[str]) -> None:
        self.readable = readable
        self.calls: list[tuple[list[str], DocumentFilters]] = []

    def documents(
        self, document_ids: Sequence[str], filters: DocumentFilters
    ) -> dict[str, FoundDocument]:
        self.calls.append((list(document_ids), filters))
        return {
            i: FoundDocument(i, i, "src", "https://example.org", WHEN)
            for i in sorted(document_ids)
            if i in self.readable
        }

    def __getattr__(self, name: str) -> Any:
        raise AssertionError(name)


def test_keeps_vector_order_and_drops_what_postgresql_refuses() -> None:
    vectors = Vectors(["c", "gone", "a", "self"])
    reader = Reader({"a", "c", "self"})
    found = similar_documents("self", vectors, reader)
    assert [d.document_id for d in found] == ["c", "a"]
    assert vectors.calls == [("self", 20, {"status": "approved"})]
    assert reader.calls == [(["c", "gone", "a"], DocumentFilters(status="approved"))]


def test_caps_the_list() -> None:
    ids = [f"d{n}" for n in range(12)]
    found = similar_documents("self", Vectors(ids), Reader(set(ids)))
    assert [d.document_id for d in found] == ids[:MAX_SIMILAR]


def test_no_vector_match_reads_nothing() -> None:
    reader = Reader(set())
    assert similar_documents("self", Vectors([]), reader) == ()
    assert reader.calls == []

from collections.abc import Sequence
from datetime import date

import pytest

from core.law_versions.build import ArticleVersion, Status
from core.law_versions.search import (
    InForce,
    LawWordingSearch,
    WordingMatch,
    content_hash,
)

LAW = "DU/2000/1"
DAY = date(2023, 1, 1)


def _in_force(article: str, text: str | None) -> InForce:
    version = ArticleVersion(article, 0, date(2022, 1, 1), None, text, Status.VERIFIED)
    return InForce(LAW, version, date(2024, 1, 1))


def _match(article: str, text: str, similarity: float) -> WordingMatch:
    return WordingMatch(LAW, article, content_hash(text), similarity)


class Stores:
    def __init__(self, matches: list[WordingMatch], rows: list[InForce]) -> None:
        self.matches, self.rows = matches, rows
        self.asked: list[tuple[str, str]] = []

    def embed_query(self, query: str) -> list[float]:
        return [1.0]

    def nearest(self, vector: Sequence[float], *, limit: int) -> list[WordingMatch]:
        return self.matches

    def in_force(self, articles: Sequence[tuple[str, str]], on: date) -> list[InForce]:
        self.asked = list(articles)
        return self.rows


def _search(stores: Stores) -> LawWordingSearch:
    return LawWordingSearch(stores, stores, stores, 0.5)


def test_keeps_only_the_wording_in_force_best_first() -> None:
    stores = Stores(
        [
            _match("1", "stary", 0.9),  # not the wording of the day
            _match("2", "b", 0.8),
            _match("1", "nowy", 0.7),
            _match("2", "b", 0.6),  # a second piece of the same wording
            _match("3", "daleki", 0.4),
            _match("4", "poza okresem", 0.6),
        ],
        [_in_force("1", "nowy"), _in_force("2", "b"), _in_force("5", None)],
    )

    hits = _search(stores).search("pytanie", DAY)

    assert [(h.version.article, h.similarity) for h in hits] == [("2", 0.8), ("1", 0.7)]
    assert stores.asked == [(LAW, "1"), (LAW, "2"), (LAW, "4")]
    assert [h.version.article for h in _search(stores).search("pytanie", DAY, limit=1)] == ["2"]


def test_no_near_piece_asks_nothing_of_the_database() -> None:
    stores = Stores([_match("1", "a", 0.1)], [])

    assert _search(stores).search("pytanie", DAY) == []
    assert stores.asked == []


@pytest.mark.parametrize(
    ("query", "limit"), [(" ", 1), ("a\x00", 1), ("a" * 4001, 1), ("a", 0), ("a", 51)]
)
def test_refuses_a_bad_argument(query: str, limit: int) -> None:
    with pytest.raises(ValueError, match=r"query is invalid|limit must be"):
        _search(Stores([], [])).search(query, DAY, limit=limit)

from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import date

import pytest

from agents.law_versions.index import index_wordings
from core.law_versions.build import ArticleVersion, Status
from core.law_versions.search import content_hash
from storage.qdrant_law import LawPoint

LAW = "DU/2000/1"
LONG = "Zdanie o prawie. " * 200


def _version(article: str, text: str | None) -> ArticleVersion:
    return ArticleVersion(article, 0, date(2022, 1, 1), None, text, Status.VERIFIED)


class Fakes:
    batch_size = 2

    def __init__(self, known: str = "") -> None:
        self.known = known
        self.points: list[LawPoint] = []
        self.titles: list[str] = []

    def missing(self, titles: Mapping[tuple[str, str, str], str]) -> set[tuple[str, str, str]]:
        return {w for w in titles if w[2] != content_hash(self.known)}

    def embed_documents(
        self, texts: Sequence[str], titles: Sequence[str] | None = None
    ) -> list[list[float]]:
        self.titles.extend(titles or [])
        return [[1.0] for _ in texts]

    def upsert(self, points: Sequence[LawPoint]) -> None:
        self.points.extend(points)


def test_embeds_each_new_wording_once_and_its_first_piece_last() -> None:
    fakes = Fakes(known="stare")
    versions = [
        _version("1", LONG),
        _version("1", LONG),
        _version("2", "stare"),
        _version("3", None),
        _version("4", "  "),
    ]

    assert index_wordings(LAW, versions, fakes, fakes) == 1

    pieces = [p.piece for p in fakes.points]
    assert len(pieces) > 1
    assert pieces == sorted(pieces, reverse=True)
    assert {(p.article, p.content_hash) for p in fakes.points} == {("1", content_hash(LONG))}


def test_gives_each_wording_its_place_as_the_title() -> None:
    fakes = Fakes()
    versions = [
        replace(_version("1", "Pierwszy."), location="Księga PIERWSZA / Tytuł I"),
        _version("2", "Drugi."),
    ]

    index_wordings(LAW, versions, fakes, fakes)

    assert fakes.titles == ["Księga PIERWSZA / Tytuł I", ""]


@pytest.mark.parametrize("order", [1, -1])
def test_a_text_with_two_places_takes_the_later_one(order: int) -> None:
    fakes = Fakes()
    versions = [
        replace(_version("1", "Ten sam."), location="Tytuł I"),
        replace(_version("1", "Ten sam."), location="Tytuł II", valid_from=date(2023, 1, 1)),
    ]

    index_wordings(LAW, versions[::order], fakes, fakes)

    assert fakes.titles == ["Tytuł II"]

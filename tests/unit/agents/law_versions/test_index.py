from collections.abc import Sequence
from datetime import date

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

    def missing(self, wordings: Sequence[tuple[str, str, str]]) -> set[tuple[str, str, str]]:
        return {w for w in wordings if w[2] != content_hash(self.known)}

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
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

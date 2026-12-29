"""Give each distinct wording of a law its vectors."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from itertools import batched
from typing import Protocol

from agents.document_processor import split_text
from core.law_versions.build import ArticleVersion
from core.law_versions.search import Wording, content_hash
from storage.qdrant_law import LawPoint

__all__ = ["index_wordings"]

_LOOKUP = 500  # wordings asked for in one call of the vector store


class Embedder(Protocol):
    @property
    def batch_size(self) -> int: ...

    def embed_documents(
        self, texts: Sequence[str], titles: Sequence[str] | None = None
    ) -> list[list[float]]: ...


class LawVectors(Protocol):
    def missing(self, titles: Mapping[tuple[str, str, str], str]) -> set[tuple[str, str, str]]: ...

    def upsert(self, points: Sequence[LawPoint]) -> None: ...


def index_wordings(
    law_key: str, versions: Sequence[ArticleVersion], embedder: Embedder, vectors: LawVectors
) -> int:
    """Embed the wordings of *versions* that have no vectors with their title; return how many.

    The place of the article in the law is the title of each piece: the measurement ranks the
    expected article higher with it (docs/design/place-in-search/design.md).

    Safe to repeat. The piece 0 of a wording is written last, so a wording that a failure
    cut short is done again.
    """
    wordings = {
        (law_key, v.article, w.content_hash): w
        for v in versions
        if v.text and v.text.strip()
        for w in [Wording(law_key, v.article, v.text)]
    }
    # A text that came back after a move has two places: the later one, in any order of rows.
    places = {
        (law_key, v.article, content_hash(v.text)): v.location
        for v in sorted(versions, key=lambda v: v.valid_from)
        if v.text
    }
    todo: list[tuple[str, str, str]] = []
    for part in batched(wordings, _LOOKUP, strict=False):
        missing = vectors.missing({key: places[key] for key in part})
        todo.extend(key for key in part if key in missing)
    pieces = [
        (key, number, wordings[key].text[start:end])
        for key in todo
        for number, (start, end) in reversed(list(enumerate(split_text(wordings[key].text))))
    ]
    for batch in batched(pieces, embedder.batch_size, strict=False):
        embedded = embedder.embed_documents(
            [text for _, _, text in batch], [places[key] for key, _, _ in batch]
        )
        vectors.upsert(
            [
                LawPoint(*key, number, vector, places[key])
                for (key, number, _), vector in zip(batch, embedded, strict=True)
            ]
        )
    return len(todo)

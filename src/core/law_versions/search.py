"""Search for the wording of a law on a given day (ADR-0020).

Each distinct wording of an article has its own vectors. The vector store only proposes
wordings; PostgreSQL decides which of them are in force on the day. A second ranking by
Polish words is joined with the vector ranking by rank.
"""

from __future__ import annotations

import hashlib
import logging
import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Protocol

from core.law_versions.build import ArticleVersion, StartBasis, Status
from core.law_versions.glossary import polish_terms
from core.law_versions.named import named_articles
from core.polish_text import query_groups
from core.search.errors import SearchSourceError
from core.search.ranking import fuse

__all__ = [
    "InForce",
    "LawHit",
    "LawWordingSearch",
    "WordMatches",
    "Wording",
    "WordingMatch",
    "content_hash",
    "question_words",
    "rank_by_words",
    "wording_places",
]

_log = logging.getLogger(__name__)

# Longest question; the limit of the document search (MAX_QUERY_CHARS of core.search.hybrid).
MAX_QUERY_CHARS = 4000
# Most articles of one answer; the limit of the document search (MAX_LIMIT).
MAX_LIMIT = 50
# Pieces taken from the vector store before the date filter; its own maximum.
CANDIDATES = 100
# Different question words that an article needs, so that one common word gives no result.
MIN_WORDS = 2
# Certain vector hits that keep their places, so that words cannot push down what the vectors
# found (docs/design/law-word-search/plan.md).
KEPT_VECTOR_HITS = 3
# Polish words that say nothing about the subject, and the short words that English shares
# with Polish (a, i, do, to, on, my). A word is dropped when any base form is listed.
_STOP_WORDS = frozenset(
    "a aby albo ale art artykuł bez bo by być czy dla do gdy gdzie go i ich ile im iż ja jak "  # noqa: SIM905
    "jaki jakiś je jeden jego jej jeszcze już każdy kiedy kto który lecz lub ma mi mieć mnie mój "
    "móc może mu musieć my na nad nasz nie niż o od on ona one oni oraz po pod przez przed przy "
    "sam się swój są ta tak także te tego tej ten to trzeba tu twój ty tylko u w we wasz wiele "
    "więc wszystek wszystko wy z za ze że żaden żeby".split()
)


# Morfeusz gives the verb "to become time-barred" another base form than the noun that the
# statutes use, so a question with the verb also counts as the noun. One way only: with the
# noun matching the verb too, the English question ranked art. 118 lower
# (docs/design/law-verb-forms/plan.md).
_LIMITATION_FORMS = ("przedawniać", "przedawnić", "przedawnienie")


def _is_limitation_verb(forms: tuple[str, ...]) -> bool:
    if "przedawniać" in forms:
        return True
    # The noun and the participle also have the perfective verb among their base forms.
    return "przedawnić" in forms and {"przedawnienie", "przedawniony"}.isdisjoint(forms)


def content_hash(text: str) -> str:
    """The identity of a wording inside its article."""
    return hashlib.sha256(text.encode()).hexdigest()


def wording_places(
    law_key: str, versions: Sequence[ArticleVersion]
) -> dict[tuple[str, str, str], str]:
    """The place in the law of each wording that gets vectors.

    A key is ``(law_key, article, content_hash)``. Blank wordings get no vectors. A text
    that came back after a move has two places: the later one, in any order of rows.
    """
    return {
        (law_key, v.article, content_hash(v.text)): v.location
        for v in sorted(versions, key=lambda v: v.valid_from)
        if v.text and v.text.strip()
    }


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
    # ``next_start`` of core.law_versions.build: an end date holds only when it is known.
    next_start: StartBasis | None


@dataclass(frozen=True)
class LawHit:
    """An article whose wording on the day is near the query.

    ``version.status`` says how far to trust the wording: never show ``review`` as certain.
    """

    law_key: str
    version: ArticleVersion
    known_until: date
    similarity: float | None  # None for an article found by its words only
    next_start: StartBasis | None


@dataclass(frozen=True)
class WordMatches:
    """The articles in force that hold a question word.

    ``articles`` counts every article in force. Each row is an article and the numbers of
    the question words it holds, best first where the word counts are equal.
    """

    articles: int
    rows: list[tuple[tuple[str, str], frozenset[int]]]


def question_words(query: str) -> list[tuple[str, ...]]:
    """The base forms of each word of *query* that can tell one article from another."""
    # "mienie" (property) is also a form of "mieć", which is a stop word.
    groups = [f for f in query_groups(query) if "mienie" in f or _STOP_WORDS.isdisjoint(f)]
    # Beside the verb, the noun is the same concept: both groups become one, which counts once.
    if any(_is_limitation_verb(forms) for forms in groups):
        groups = [
            _LIMITATION_FORMS if _is_limitation_verb(forms) or "przedawnienie" in forms else forms
            for forms in groups
        ]
    return list(dict.fromkeys(groups))  # two forms of one word are one word


def rank_by_words(matches: WordMatches, words: int) -> list[tuple[str, str]]:
    """``(law_key, article)`` of the rows with enough words, rare words counting more."""
    held = [sum(number in row for _, row in matches.rows) for number in range(words)]
    weights = [math.log(1 + matches.articles / count) if count else 0.0 for count in held]
    enough = [(key, row) for key, row in matches.rows if len(row) >= min(MIN_WORDS, words)]
    # The sort is stable: equal scores keep the order of the store.
    enough.sort(key=lambda item: -sum(weights[number] for number in item[1]))
    return [key for key, _ in enough[:CANDIDATES]]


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

    def word_matches(self, words: Sequence[tuple[str, ...]], on: date) -> WordMatches:
        """The articles in force on *on* that hold a form of any of *words*."""
        ...

    def laws(self, on: date) -> list[tuple[str, str]]:
        """``(law_key, title)`` of each law with a wording for *on*."""
        ...

    def loaded(self) -> list[tuple[str, str, date]]:
        """``(law_key, title, known_until)`` of each stored law."""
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
        """The articles that *query* names, then those near by vector or words, on *on*.

        A named article has similarity 1.0. Otherwise an article is a hit only when the
        wording that matched is the one in force: a match on an older or later wording gives
        nothing. A day that no build covers gives nothing. When the embedder or the vector
        store raises ``SearchSourceError``, the words answer; the error passes on when they
        and the names find nothing. The errors of PostgreSQL pass through.
        """
        if not query.strip() or len(query) > MAX_QUERY_CHARS or "\x00" in query:
            raise ValueError("query is invalid")
        if not 1 <= limit <= MAX_LIMIT:
            raise ValueError(f"limit must be 1 to {MAX_LIMIT}")
        hits = {(h.law_key, h.version.article): h for h in self._named(query, on)}
        down: SearchSourceError | None = None
        near: list[LawHit] = []
        try:
            near = self._near(query, on)
        except SearchSourceError as exc:
            _log.warning("law vector search is down: %s", type(exc).__name__)
            down = exc
        for hit in self._join(near, query, on):
            hits.setdefault((hit.law_key, hit.version.article), hit)
        if down and not hits:
            raise down
        return list(hits.values())[:limit]

    def _join(self, near: list[LawHit], query: str, on: date) -> list[LawHit]:
        """The first vector hits as they are, then both rankings joined, best first.

        The first ``KEPT_VECTOR_HITS`` hits of *near* that need no check, and the hits
        before them, keep their places.
        """
        # One call, so one cap of words; the Polish words of the glossary come first.
        words = question_words(f"{polish_terms(query)} {query}")
        if not words:
            return near
        by_key = {(hit.law_key, hit.version.article): hit for hit in near}
        texts = rank_by_words(self._versions.word_matches(words, on), len(words))
        head: list[tuple[str, str]] = []
        certain = 0
        for key, hit in by_key.items():
            if certain == KEPT_VECTOR_HITS:
                break
            head.append(key)
            certain += hit.version.status != Status.REVIEW
        rest = [key for key in fuse(list(by_key), texts) if key not in head]
        ranked = (head + rest)[:CANDIDATES]
        missing = [key for key in ranked if key not in by_key]
        if missing:
            for row in self._versions.in_force(missing, on):
                if row.version.text is not None:
                    by_key[row.law_key, row.version.article] = LawHit(
                        row.law_key, row.version, row.known_until, None, row.next_start
                    )
        return [by_key[key] for key in ranked if key in by_key]

    def _named(self, query: str, on: date) -> list[LawHit]:
        """The articles that *query* names and a law is certain for."""
        hits: list[LawHit] = []
        for named in named_articles(query):
            if named.law_key:
                keys = [named.law_key]
            else:
                keys = [key for key, _, _ in self._versions.loaded()]
                # A law with no wording for the day may have the number too.
                if set(keys) - {key for key, _ in self._versions.laws(on)}:
                    continue
            rows = self._versions.in_force([(key, named.article) for key in keys], on)
            # A repealed article (no text) still makes the number belong to two laws.
            if len(rows) == 1 and rows[0].version.text is not None:
                row = rows[0]
                hits.append(LawHit(row.law_key, row.version, row.known_until, 1.0, row.next_start))
        return hits

    def _near(self, query: str, on: date) -> list[LawHit]:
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
                    LawHit(
                        row.law_key,
                        row.version,
                        row.known_until,
                        match.similarity,
                        row.next_start,
                    ),
                )
        return list(hits.values())

    def read(self, articles: Sequence[tuple[str, str]], on: date) -> list[InForce]:
        """The wording on *on* of each ``(law_key, article)`` that the newest build covers."""
        return self._versions.in_force(articles, on)

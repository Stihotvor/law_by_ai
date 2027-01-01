"""Where the expected article ranks in the search of "Law on a date" (``docs/evals/law-search.md``).

The questions are in ``data/eval/law_search.json``. ``scripts/eval_law_search.py`` runs them.
"""

from __future__ import annotations

import hashlib
import json
import math
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from itertools import batched
from pathlib import Path
from typing import Protocol

from agents.law_versions.answer import MAX_HITS, MAX_MORE_HITS, MAX_SOURCES
from core.law_keys import check_law_key
from core.law_versions.build import ArticleVersion, Status
from core.law_versions.named import named_articles
from core.law_versions.search import (
    InForce,
    LawHit,
    QueryEmbedder,
    WordingIndex,
    WordingMatch,
    wording_places,
)
from core.search.errors import SearchSourceError

LANGUAGES = ("pl", "en", "uk")
# The first 4 (the size of a written answer), 6 (shown by the page) and 15 ("Show more").
CUTS = (MAX_SOURCES, MAX_HITS, MAX_MORE_HITS)
_LOOKUP = 500  # wordings asked for in one call of the vector store, as the indexing does


class LawSearchEvalError(Exception):
    """The run would give numbers that mislead.

    Not a ``SearchSourceError``: the search would catch that and answer from the words alone.
    """


@dataclass(frozen=True)
class Question:
    law_key: str
    article: str
    language: str
    text: str


@dataclass(frozen=True)
class Result:
    question: Question
    rank: int | None  # 1 is first; None: not in the first MAX_MORE_HITS
    written: bool  # among the wordings that a written answer reads
    review: bool  # the expected wording needs review


@dataclass(frozen=True)
class Build:
    law_key: str
    title: str
    known_until: date
    digest: str


def load_questions(path: Path) -> tuple[date, list[Question]]:
    """Read the day and the questions; raise ``ValueError`` for a set that cannot be used."""
    data = json.loads(path.read_text(encoding="utf-8"))
    questions: list[Question] = []
    for law_key, articles in data["laws"].items():
        check_law_key(law_key)
        for article, texts in articles.items():
            if set(texts) != set(LANGUAGES):
                raise ValueError(f"{law_key} art. {article}: needs {', '.join(LANGUAGES)}")
            for language in LANGUAGES:
                # No number at all: the search parser does not see every way to name an article.
                text = texts[language]
                if named_articles(text) or any(map(str.isdigit, text)):
                    raise ValueError(f"{law_key} art. {article}: a question names an article")
                questions.append(Question(law_key, article, language, texts[language]))
    if not questions:
        raise ValueError("no questions")
    return date.fromisoformat(data["day"]), questions


class GuardedEmbedder:
    """An embedder whose failure stops the run."""

    def __init__(self, embedder: QueryEmbedder) -> None:
        self._embedder = embedder

    def embed_query(self, query: str) -> list[float]:
        try:
            return self._embedder.embed_query(query)
        except SearchSourceError as exc:
            raise LawSearchEvalError(f"the embedder failed: {type(exc).__name__}") from exc


class GuardedIndex:
    """A vector store whose failure stops the run."""

    def __init__(self, index: WordingIndex) -> None:
        self._index = index

    def nearest(self, vector: Sequence[float], *, limit: int) -> list[WordingMatch]:
        try:
            return self._index.nearest(vector, limit=limit)
        except SearchSourceError as exc:
            raise LawSearchEvalError(f"the vector store failed: {type(exc).__name__}") from exc


class Versions(Protocol):
    def loaded(self) -> list[tuple[str, str, date]]: ...

    def build(self, law_key: str) -> tuple[list[ArticleVersion], date] | None: ...

    def in_force(self, articles: Sequence[tuple[str, str]], on: date) -> list[InForce]: ...


class Vectors(Protocol):
    def missing(self, titles: Mapping[tuple[str, str, str], str]) -> set[tuple[str, str, str]]: ...


class Search(Protocol):
    def search(self, query: str, on: date, *, limit: int = 10) -> list[LawHit]: ...


def check_ready(
    versions: Versions, vectors: Vectors, day: date, questions: Sequence[Question]
) -> tuple[list[Build], set[tuple[str, str]]]:
    """The builds that will be searched, and the expected articles that need review.

    Raise when the loaded laws are not those of the questions, when a wording has no vectors
    or when an expected article has no wording on *day*.
    """
    titles = {key: title for key, title, _ in versions.loaded()}
    wanted = {q.law_key for q in questions}
    if set(titles) != wanted:
        raise LawSearchEvalError(
            f"loaded laws {sorted(titles)} are not the laws of the questions {sorted(wanted)}"
        )
    builds: list[Build] = []
    for law_key in sorted(wanted):
        stored = versions.build(law_key)
        if stored is None:
            raise LawSearchEvalError(f"{law_key} has no build")
        rows, known_until = stored
        places = wording_places(law_key, rows)
        for part in batched(places, _LOOKUP, strict=False):
            if missing := vectors.missing({key: places[key] for key in part}):
                raise LawSearchEvalError(f"{law_key}: {len(missing)} wordings have no vectors")
        digest = hashlib.sha256("\n".join(sorted(map(repr, rows))).encode()).hexdigest()
        builds.append(Build(law_key, titles[law_key], known_until, digest[:12]))

    expected = list(dict.fromkeys((q.law_key, q.article) for q in questions))
    rows_on_day = {(r.law_key, r.version.article): r for r in versions.in_force(expected, day)}
    absent = [k for k in expected if k not in rows_on_day or rows_on_day[k].version.text is None]
    if absent:
        raise LawSearchEvalError(f"no wording on {day}: {absent}")
    review = {k for k in expected if rows_on_day[k].version.status == Status.REVIEW}
    return builds, review


class TimedSearch:
    """A search that records the seconds of each call."""

    def __init__(self, search: Search, clock: Callable[[], float] = time.perf_counter) -> None:
        self._search = search
        self._clock = clock
        self.seconds: list[float] = []

    def search(self, query: str, on: date, *, limit: int = 10) -> list[LawHit]:
        start = self._clock()
        hits = self._search.search(query, on, limit=limit)
        self.seconds.append(self._clock() - start)
        return hits


def time_summary(seconds: Sequence[float]) -> str:
    """Return the count, p50, p95 (nearest rank) and highest time."""
    ordered = sorted(seconds)

    def rank(share: int) -> float:
        return ordered[math.ceil(share * len(ordered) / 100) - 1] * 1000

    return (
        f"{len(ordered)} searches: p50 {rank(50):.0f} ms, p95 {rank(95):.0f} ms, "
        f"highest {rank(100):.0f} ms"
    )


def measure(
    search: Search, questions: Sequence[Question], day: date, review: set[tuple[str, str]]
) -> list[Result]:
    """Ask each question once, as the page does."""
    results: list[Result] = []
    for q in questions:
        hits = search.search(q.text, day, limit=MAX_MORE_HITS)
        keys = [(h.law_key, h.version.article) for h in hits]
        key = (q.law_key, q.article)
        rank = keys.index(key) + 1 if key in keys else None
        read = [h for h in hits[:MAX_HITS] if h.version.status != Status.REVIEW][:MAX_SOURCES]
        written = any((h.law_key, h.version.article) == key for h in read)
        results.append(Result(q, rank, written, key in review))
    return results


def _counts(results: Sequence[Result]) -> list[str]:
    total = len(results)
    found = [sum(r.rank is not None and r.rank <= cut for r in results) for cut in CUTS]
    found.append(sum(r.written for r in results))
    return [f"{count} of {total} ({count / total:.2f})" for count in found]


def _table(head: Sequence[str], rows: Sequence[Sequence[str]]) -> list[str]:
    lines = [head, ["---"] * len(head), *rows]
    return [f"| {' | '.join(line)} |" for line in lines]


def render(
    results: Sequence[Result],
    day: date,
    builds: Sequence[Build],
    facts: Mapping[str, str],
) -> str:
    """The report in Markdown."""
    heads = [*(f"First {cut}" for cut in CUTS), "Written answer reads it"]
    by_language = [
        [language, *_counts([r for r in results if r.question.language == language])]
        for language in LANGUAGES
    ]
    by_law = [
        [b.title, *_counts([r for r in results if r.question.law_key == b.law_key])] for b in builds
    ]
    by_question: dict[tuple[str, str], dict[str, Result]] = {}
    for r in results:
        q = r.question
        by_question.setdefault((q.law_key, q.article), {})[q.language] = r
    ranks = [
        [
            law_key,
            article,
            *(str(found[la].rank or f"not in {MAX_MORE_HITS}") for la in LANGUAGES),
            "yes" if found[LANGUAGES[0]].review else "",
        ]
        for (law_key, article), found in by_question.items()
    ]
    lines = [
        "# Law search quality",
        "",
        "Where the expected article ranks in the search of the page 'Law on a date'.",
        "Written by `scripts/eval_law_search.py`. Do not edit the numbers by hand.",
        "The questions are few for each law, so one question moves a law row a lot. The rows of a",
        "law do not compare with older measurements on that law alone: the other laws compete.",
        "",
        "## Run",
        "",
        *(f"- {name}: {value}" for name, value in {"Day asked": str(day), **facts}.items()),
        "",
        "Two runs compare only when these lines and the builds below are the same.",
        "",
        *_table(
            ["Law", "Act", "Covered to", "Build"],
            [[b.title, b.law_key, str(b.known_until), b.digest] for b in builds],
        ),
        "",
        "## By language",
        "",
        *_table(["Language", *heads], by_language),
        *_table(["All", *heads], [["all", *_counts(results)]])[2:],
        "",
        "## By law",
        "",
        *_table(["Law", *heads], by_law),
        "",
        "## Rank of the expected article",
        "",
        "A written answer reads the first 4 of the first 6 hits that need no review.",
        "",
        *_table(["Act", "Article", *LANGUAGES, "In review"], ranks),
        "",
    ]
    return "\n".join(lines)

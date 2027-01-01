import json
from collections.abc import Sequence
from datetime import date
from pathlib import Path

import pytest

from core.law_versions.build import ArticleVersion, Status
from core.law_versions.search import InForce, LawWordingSearch, WordingMatch, WordMatches
from core.search.errors import SearchSourceError
from evals.law_search import (
    LANGUAGES,
    GuardedEmbedder,
    GuardedIndex,
    LawSearchEvalError,
    Question,
    TimedSearch,
    check_ready,
    load_questions,
    measure,
    render,
    time_summary,
)

LAW = "DU/2000/1"
DAY = date(2024, 4, 1)
QUESTIONS = Path(__file__).resolve().parents[3] / "data" / "eval" / "law_search.json"


def _version(article: str, text: str | None = "tekst", status: Status = Status.VERIFIED):
    return ArticleVersion(article, 0, date(2022, 1, 1), None, text, status)


class Stores:
    """The database, the vector store and the embedder of a search."""

    def __init__(self, *versions: ArticleVersion) -> None:
        self.versions = list(versions)
        self.absent: set[tuple[str, str, str]] = set()
        self.found: list[tuple[str, str]] = []
        self.down = ""

    def loaded(self):
        return [(LAW, "Ustawa", date(2025, 1, 1))]

    def build(self, law_key: str):
        return self.versions, date(2025, 1, 1)

    def in_force(self, articles: Sequence[tuple[str, str]], on: date):
        return [
            InForce(LAW, v, date(2025, 1, 1), None)
            for v in self.versions
            if (LAW, v.article) in articles
        ]

    def missing(self, titles):
        return self.absent

    def word_matches(self, words, on):
        return WordMatches(len(self.versions), [(key, frozenset({0, 1})) for key in self.found])

    def laws(self, on):
        return [(LAW, "Ustawa")]

    def embed_query(self, query: str) -> list[float]:
        if self.down == "embedder":
            raise SearchSourceError("down")
        return [1.0]

    def nearest(self, vector, *, limit: int) -> list[WordingMatch]:
        if self.down == "vectors":
            raise SearchSourceError("down")
        return []

    def search(self) -> LawWordingSearch:
        return LawWordingSearch(self, GuardedEmbedder(self), GuardedIndex(self), 0.3)


def _questions(article: str = "1") -> list[Question]:
    return [Question(LAW, article, language, "prawo spadkowe") for language in LANGUAGES]


def _write(tmp_path: Path, laws: object) -> Path:
    path = tmp_path / "questions.json"
    path.write_text(json.dumps({"day": "2024-04-01", "laws": laws}), encoding="utf-8")
    return path


def test_committed_set_is_usable() -> None:
    day, questions = load_questions(QUESTIONS)

    assert day == DAY
    assert len({q.law_key for q in questions}) == 6
    assert len(questions) >= 100


@pytest.mark.parametrize(
    ("laws", "message"),
    [
        ({LAW: {"1": {"pl": "a", "en": "b"}}}, "needs"),
        ({LAW: {"1": {"pl": "Co mówi art. 415?", "en": "b", "uk": "c"}}}, "names an article"),
        ({LAW: {"1": {"pl": "a", "en": "Under article 415, who pays?", "uk": "c"}}}, "names"),
        ({}, "no questions"),
    ],
)
def test_unusable_set_is_refused(tmp_path: Path, laws: object, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        load_questions(_write(tmp_path, laws))


@pytest.mark.parametrize("part", ["embedder", "vectors"])
def test_failing_vector_part_stops_the_run_although_words_find_the_article(part: str) -> None:
    stores = Stores(_version("1"))
    stores.found = [(LAW, "1")]
    stores.down = part

    with pytest.raises(LawSearchEvalError):
        measure(stores.search(), _questions(), DAY, set())


def test_rank_and_written_answer_skip_wordings_in_review() -> None:
    stores = Stores(
        *[_version(str(n), status=Status.REVIEW) for n in range(1, 5)],
        *[_version(str(n)) for n in range(5, 8)],
    )
    stores.found = [(LAW, str(n)) for n in range(1, 8)]

    fifth = measure(stores.search(), _questions("5"), DAY, set())[0]
    seventh = measure(stores.search(), _questions("7"), DAY, set())[0]
    absent = measure(stores.search(), _questions("9"), DAY, set())[0]

    assert (fifth.rank, fifth.written) == (5, True)
    assert (seventh.rank, seventh.written) == (7, False)  # not in the first 6 of the page
    assert (absent.rank, absent.written) == (None, False)


def test_ready_laws_give_their_builds_and_reviewed_articles() -> None:
    stores = Stores(_version("1", status=Status.REVIEW))

    builds, review = check_ready(stores, stores, DAY, _questions())

    assert [(b.law_key, b.title, len(b.digest)) for b in builds] == [(LAW, "Ustawa", 12)]
    assert review == {(LAW, "1")}


def test_other_laws_than_those_of_the_questions_stop_the_run() -> None:
    stores = Stores(_version("1"))

    with pytest.raises(LawSearchEvalError, match="are not the laws"):
        check_ready(stores, stores, DAY, [Question("DU/2000/2", "1", "pl", "x")])


def test_wording_without_vectors_stops_the_run() -> None:
    stores = Stores(_version("1"))
    stores.absent = {(LAW, "1", "hash")}

    with pytest.raises(LawSearchEvalError, match="no vectors"):
        check_ready(stores, stores, DAY, _questions())


@pytest.mark.parametrize("versions", [[_version("1", text=None)], [_version("2")]])
def test_expected_article_without_wording_stops_the_run(versions: list[ArticleVersion]) -> None:
    stores = Stores(*versions)

    with pytest.raises(LawSearchEvalError, match="no wording"):
        check_ready(stores, stores, DAY, _questions())


def test_law_without_build_stops_the_run() -> None:
    stores = Stores()
    stores.build = lambda law_key: None  # type: ignore[method-assign]

    with pytest.raises(LawSearchEvalError, match="no build"):
        check_ready(stores, stores, DAY, _questions())


def test_report_counts_by_language_and_law() -> None:
    stores = Stores(_version("1", status=Status.REVIEW))
    stores.found = [(LAW, "1")]
    builds, review = check_ready(stores, stores, DAY, _questions())
    results = measure(stores.search(), _questions(), DAY, review)

    report = render(results, DAY, builds, {"Model": "m (8-bit)"})

    assert "- Day asked: 2024-04-01" in report
    assert "- Model: m (8-bit)" in report
    assert "| pl | 1 of 1 (1.00) | 1 of 1 (1.00) | 1 of 1 (1.00) | 0 of 1 (0.00) |" in report
    assert "| Ustawa | 3 of 3 (1.00) |" in report
    assert "| DU/2000/1 | 1 | 1 | 1 | 1 | yes |" in report


def test_time_summary_takes_the_nearest_rank() -> None:
    seconds = [n / 1000 for n in range(100, 0, -1)]
    assert time_summary(seconds) == "100 searches: p50 50 ms, p95 95 ms, highest 100 ms"
    assert time_summary([0.2]) == "1 searches: p50 200 ms, p95 200 ms, highest 200 ms"


def test_a_timed_search_records_each_call() -> None:
    calls: list[tuple[str, date, int]] = []

    class Fake:
        def search(self, query: str, on: date, *, limit: int = 10) -> list:
            calls.append((query, on, limit))
            return []

    ticks = iter([1.0, 1.5, 2.0, 2.25])
    timed = TimedSearch(Fake(), lambda: next(ticks))
    assert timed.search("a", DAY, limit=3) == []
    timed.search("b", DAY)
    assert timed.seconds == [0.5, 0.25]
    assert calls == [("a", DAY, 3), ("b", DAY, 10)]

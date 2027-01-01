"""The search eval: latency, recall from search results, targets and the report."""

import importlib.util
import sys
from collections import Counter
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType

import pytest

from core.citations import Answer, Citation, NoReliableAnswer
from core.search.cited_answers import CitedAnswer
from core.search.hybrid import FoundDocument, SearchHit, SearchResult
from evals.search_corpus import Query

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "eval_search.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("eval_search", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


ev = _load()
QUERIES = [
    Query(f"{lang}-q", lang, f"question {lang}", frozenset({"DU/2024/1"}))
    for lang in ("pl", "en", "uk")
]
ACTS = {"https://example.org/1": "DU/2024/1"}


def _result(url: str, *down: str) -> SearchResult:
    document = FoundDocument("id", "Tytuł", "test", url, datetime(2026, 1, 1, tzinfo=UTC))
    return SearchResult((SearchHit(document, "quote", 0.9),), frozenset(down))


@pytest.mark.parametrize(
    ("seconds", "expected"), [([1.0], 1.0), ([float(n) for n in range(100, 0, -1)], 95.0)]
)
def test_p95_is_the_nearest_rank(seconds: list[float], expected: float) -> None:
    assert ev.p95(seconds) == expected


def test_p95_of_nothing_is_an_error() -> None:
    with pytest.raises(ValueError, match="no measurements"):
        ev.p95([])


def test_recall_and_missed_questions_come_from_the_urls_of_the_hits() -> None:
    def search(query: str) -> SearchResult:
        return _result("https://example.org/2" if query.endswith("uk") else "https://example.org/1")

    found = ev.measure(search, QUERIES, ACTS)
    assert found.recall == {"pl": 1.0, "en": 1.0, "uk": 0.0}
    assert found.missed == ("uk-q",)
    assert not found.passed


def test_the_eval_stops_when_a_part_of_the_search_is_down() -> None:
    with pytest.raises(ev.SearchEvalError, match="vector"):
        ev.measure(lambda _: _result("https://example.org/1", "vector"), QUERIES, ACTS)


def test_no_questions_are_refused() -> None:
    with pytest.raises(ev.SearchEvalError, match="no questions"):
        ev.measure(lambda _: _result("u"), [], ACTS)


@pytest.mark.parametrize(
    ("uk", "seconds", "passed"), [(0.8, 2.9, True), (0.75, 2.9, False), (0.8, 3.0, False)]
)
def test_every_target_must_be_met(uk: float, seconds: float, passed: bool) -> None:
    found = ev.Measurement({"pl": 1.0, "en": 1.0, "uk": uk}, seconds, ())
    assert found.passed is passed
    assert ("every target is met" in ev.render(found, "m", "cpu")) is passed


def test_the_report_names_the_model_the_cpu_and_the_misses() -> None:
    found = ev.Measurement({"pl": 1.0, "en": 0.9, "uk": 0.85}, 1.234, ("uk-used-car",))
    report = ev.render(found, "some-model", "some cpu")
    for part in ("| recall@5, uk | 0.85 |", "| 1.23 s |", "`some-model`", "some cpu"):
        assert part in report
    assert "- uk-used-car" in report


def test_load_needs_a_confirmation(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv(ev.ENABLE_VAR, raising=False)
    assert ev.main(["load"]) == 2
    assert ev.ENABLE_VAR in capsys.readouterr().err


def _decided(urls: Sequence[str]) -> CitedAnswer:
    citations = tuple(Citation(url, "q", 0.9) for url in urls)
    result = Answer(citations, 0.9, "n") if urls else NoReliableAnswer((), "n")
    return CitedAnswer(result, SearchResult(()))


def test_answers_are_counted_per_kind_and_against_the_expected_acts() -> None:
    questions = [
        ev.Question("a", "en", "right", frozenset({"A"}), "answerable"),
        ev.Question("b", "en", "wrong", frozenset({"A"}), "answerable"),
        ev.Question("c", "en", "legal", frozenset(), "legal"),
        ev.Question("d", "uk", "refused", frozenset(), "off_topic"),
    ]
    answers = {"right": ["u2", "u1"], "wrong": ["u2"], "legal": ["u1"], "refused": []}

    counts = ev.count_answers(lambda q: _decided(answers[q]), questions, {"u1": "A", "u2": "B"})

    assert (counts["en"]["right"], counts["en"]["first"], counts["en"]["wrong"]) == (1, 0, 1)
    assert (counts["en"]["legal_answered"], counts["uk"]["off_topic_answered"]) == (1, 0)
    assert (counts["en"]["citations"], counts["en"]["outside"]) == (4, 3)
    assert "| of them answered | 0 | 1 | 0 |" in ev.render_answers("Answers", counts)


def test_more_unanswerable_answers_than_recorded_is_a_regression(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(ev, "MAX_UNANSWERABLE_ANSWERED", {"en": 1})
    counts = {"en": Counter(legal_answered=1, off_topic_answered=1)}

    assert ev.regressions([counts]) == ["en"]
    assert ev.regressions([{"en": Counter(legal_answered=1)}]) == []


def test_every_question_file_is_readable() -> None:
    for path in (ev.UNANSWERABLE_PATH, ev.HELDOUT_PATH):
        questions = ev.load_questions(path)
        assert {q.lang for q in questions} == {"pl", "en", "uk"}


def test_a_regression_shows_in_the_report() -> None:
    found = ev.Measurement({"pl": 1.0, "en": 1.0, "uk": 1.0}, 0.1, ())

    report = ev.render(found, "m", "cpu", ["en"])

    assert "a target is not met" in report
    assert "more unanswerable questions answered than recorded: en" in report

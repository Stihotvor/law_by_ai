"""``CitedAnswerService``: answer, refusal, failed sources and what is saved."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any
from unittest.mock import MagicMock

import pytest

from core.answers import MAX_LABEL_LENGTH, validate_answer
from core.citations import Answer, NoReliableAnswer
from core.documents import DocumentFilters
from core.notices import NOT_LEGAL_ADVICE_NOTICE, WEAK_MATCH_NOTICE
from core.search.cited_answers import CitedAnswerService
from core.search.errors import SearchUnavailableError
from core.search.hybrid import MAX_LIMIT, FoundDocument, SearchHit, SearchResult

WHEN = datetime(2026, 1, 1, tzinfo=UTC)


def _hit(name: str, score: float, url: str | None = None, title: str = "Ustawa") -> SearchHit:
    link = url or f"https://example.org/{name}"
    return SearchHit(FoundDocument(name, title, "src", link, WHEN), f"quote {name}", score)


def _service(
    hits: Sequence[SearchHit] = (), unavailable: frozenset[str] = frozenset()
) -> tuple[CitedAnswerService, MagicMock, MagicMock]:
    search, store = MagicMock(), MagicMock()
    search.search.return_value = SearchResult(tuple(hits), unavailable)
    return CitedAnswerService(search, store, 0.5), search, store


def test_strong_hits_give_an_answer_with_citations_best_first() -> None:
    service, _, store = _service([_hit("a", 0.6), _hit("b", 0.9), _hit("c", 0.2)])
    answer = service.evaluate("pytanie")
    assert isinstance(answer.result, Answer)
    assert [c.document_id for c in answer.result.citations] == ["b", "a"]
    first = answer.result.citations[0]
    assert (first.quote, first.law, first.confidence) == ("quote b", "Ustawa", 0.9)
    assert answer.result.notice == NOT_LEGAL_ADVICE_NOTICE
    assert len(answer.found.hits) == 3
    store.save.assert_not_called()


@pytest.mark.parametrize("hits", [[], [_hit("a", 0.4)]])
def test_weak_or_no_hits_give_a_refusal_with_the_notice(hits: list[SearchHit]) -> None:
    service, _, _ = _service(hits)
    result = service.evaluate("pytanie").result
    assert isinstance(result, NoReliableAnswer)
    assert len(result.closest_sources) == len(hits)
    assert result.notice == NOT_LEGAL_ADVICE_NOTICE


def test_a_hit_with_a_bad_link_is_not_cited() -> None:
    service, _, _ = _service([_hit("a", 0.9, url="javascript:alert(1)")])
    assert isinstance(service.evaluate("pytanie").result, NoReliableAnswer)


def test_one_source_down_still_answers_and_says_so() -> None:
    service, _, _ = _service([_hit("a", 0.9)], frozenset({"vector"}))
    answer = service.evaluate("pytanie")
    assert isinstance(answer.result, Answer)
    assert answer.found.unavailable == {"vector"}


def test_all_sources_down_is_an_error_and_saves_nothing() -> None:
    service, search, store = _service()
    search.search.side_effect = SearchUnavailableError("down")
    with pytest.raises(SearchUnavailableError):
        service.answer("u1", "pytanie")
    store.save.assert_not_called()


def test_answer_saves_the_result_for_the_user_and_passes_the_filters() -> None:
    service, search, store = _service([_hit("a", 0.9)])
    filters = DocumentFilters(area="family")
    saved: Any = service.answer("u1", "pytanie", filters=filters)
    assert saved is store.save.return_value
    user, question, result = store.save.call_args.args
    assert (user, question) == ("u1", "pytanie")
    assert isinstance(result, Answer)
    assert search.search.call_args.kwargs["filters"] is filters


def test_the_largest_result_with_long_titles_passes_the_store_rules() -> None:
    hits = [_hit(f"d{i}", 0.9, title="Ż" * 512) for i in range(MAX_LIMIT)]
    service, _, _ = _service(hits)
    result = service.evaluate("pytanie", limit=MAX_LIMIT).result
    assert isinstance(result, Answer)
    validate_answer("pytanie", result)
    label = result.citations[0].law
    assert label is not None
    assert len(label) == MAX_LABEL_LENGTH
    assert label.endswith("…")


def test_a_citation_names_the_article_of_its_quote() -> None:
    search = MagicMock()
    search.search.return_value = SearchResult((_hit("a", 0.9),))
    service = CitedAnswerService(search, MagicMock(), 0.5, {"a": "Art. 5.\nquote a"}.get)
    result = service.evaluate("pytanie").result
    assert isinstance(result, Answer)
    assert result.citations[0].article == "Art. 5"


@pytest.mark.parametrize("text", [None, "quote a\nArt. 1.\nX."], ids=["no text", "before articles"])
def test_a_citation_without_an_article_has_no_label(text: str | None) -> None:
    search = MagicMock()
    search.search.return_value = SearchResult((_hit("a", 0.9),))
    service = CitedAnswerService(search, MagicMock(), 0.5, lambda _: text)
    result = service.evaluate("pytanie").result
    assert isinstance(result, Answer)
    assert result.citations[0].article is None


def test_a_weak_answer_keeps_the_quotes_and_says_so_in_its_notice() -> None:
    service, search, _ = _service()
    search.search.return_value = SearchResult((_hit("a", 0.9),), weak=True)
    answer = service.evaluate("pytanie")
    assert isinstance(answer.result, Answer)
    assert [c.quote for c in answer.result.citations] == ["quote a"]
    assert answer.result.notice == f"{WEAK_MATCH_NOTICE} {NOT_LEGAL_ADVICE_NOTICE}"


def test_a_weak_refusal_keeps_the_usual_notice() -> None:
    service, search, _ = _service()
    search.search.return_value = SearchResult((_hit("a", 0.4),), weak=True)
    assert service.evaluate("pytanie").result.notice == NOT_LEGAL_ADVICE_NOTICE

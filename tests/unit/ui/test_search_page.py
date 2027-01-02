"""Search page: facets, citations, refusal, notice, history, errors and session rules.

The search, the store and Redis are faked; the confidence rule is the real one.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from redis.exceptions import RedisError
from streamlit.testing.v1 import AppTest

from core.answers import AnswerStoreError
from core.citations import Answer, NoReliableAnswer
from core.documents import DocumentFilters, FacetCount
from core.notices import NOT_LEGAL_ADVICE_NOTICE, WEAK_MATCH_NOTICE
from core.search.cited_answers import CitedAnswerService
from core.search.errors import SearchUnavailableError
from core.search.hybrid import FoundDocument, SearchHit, SearchResult
from ui.components.no_access import NO_ACCESS_MESSAGE

PAGE = str(Path(__file__).resolve().parents[3] / "src" / "ui" / "views" / "search.py")
WHEN = datetime(2026, 1, 2, tzinfo=UTC)
COUNTS = [
    FacetCount("area", "family", 3),
    FacetCount("area", "taxes", 1),
    FacetCount("doc_type", "Ustawa", 4),
]


def _hit(name: str, area: str | None = "family", score: float = 0.8) -> SearchHit:
    document = FoundDocument(
        name, f"**{name}**", "sejm_eli", f"https://example.org/{name}", WHEN, area, None, "Ustawa"
    )
    return SearchHit(document, f"<b>quote {name}</b>", score)


@dataclass
class Env:
    """The fake search and what the page asked."""

    hits: list[SearchHit] = field(default_factory=lambda: [_hit("a"), _hit("b", "taxes")])
    unavailable: frozenset[str] = frozenset()
    weak: bool = False
    error: Exception | None = None
    counts: list[FacetCount] = field(default_factory=lambda: list(COUNTS))
    counts_error: Exception | None = None
    count_filters: list[DocumentFilters] = field(default_factory=list)
    searches: list[tuple[str, DocumentFilters]] = field(default_factory=list)
    tenant: str | None = "t-1"
    throttled: bool = False
    redis_error: Exception | None = None
    saved: list[tuple[str, str, Any]] = field(default_factory=list)
    save_error: Exception | None = None
    laws: list[tuple[str, str, date]] = field(
        default_factory=lambda: [("DU/1964/93", "**Civil Code**", date(2026, 1, 1))]
    )
    laws_error: Exception | None = None
    links: list[tuple[str, str]] = field(default_factory=list)

    def law_version_store(self) -> Env:
        return self

    def loaded(self) -> list[tuple[str, str, date]]:
        if self.laws_error is not None:
            raise self.laws_error
        return self.laws

    def page_link(self, page: str, *, label: str) -> None:
        self.links.append((page, label))

    def service(self) -> CitedAnswerService:
        store: Any = self
        return CitedAnswerService(self, store, 0.5)

    def save(self, user_id: str, question: str, result: Any) -> None:
        self.saved.append((user_id, question, result))
        if self.save_error is not None:
            raise self.save_error

    def search(
        self, query: str, *, filters: DocumentFilters | None = None, limit: int = 10
    ) -> SearchResult:
        assert filters is not None
        self.searches.append((query, filters))
        if self.error is not None:
            raise self.error
        hits = [h for h in self.hits if filters.area in (None, h.document.area)]
        return SearchResult(tuple(hits), self.unavailable, self.weak)

    def facet_counts(self, *, filters: DocumentFilters) -> list[FacetCount]:
        self.count_filters.append(filters)
        if self.counts_error is not None:
            raise self.counts_error
        return self.counts

    def hit(self, user_id: str) -> bool:
        if self.redis_error is not None:
            raise self.redis_error
        return not self.throttled


@pytest.fixture
def env() -> Iterator[Env]:
    state = Env()
    with (
        patch("ui.components.auth._store", lambda: state),
        patch("ui.components.auth._redis_client", lambda: object()),
        patch("ui.search_service.get_answer_service", state.service),
        patch("core.security.tenant.get_current_tenant", lambda: state.tenant),
        patch("core.security.actor_throttle.ActorThrottle", lambda *_: state),
        patch("streamlit.page_link", state.page_link),
    ):
        yield state


def _page(user_id: str | None = "u1") -> AppTest:
    at = AppTest.from_file(PAGE, default_timeout=30)
    if user_id is not None:
        at.session_state["user"] = {"id": user_id, "role": "user", "email": "u@x.com"}
    return _run(at)


def _run(at: AppTest) -> AppTest:
    at.run()
    assert not at.exception
    return at


def _search(at: AppTest, text: str) -> AppTest:
    at.text_input[0].set_value(text)
    at.button[0].click()
    return _run(at)


def _texts(at: AppTest) -> list[str]:
    return [t.value for t in at.text]


def _errors(at: AppTest) -> list[str]:
    return [e.value for e in at.error]


def test_the_page_searches_only_after_a_submit(env: Env) -> None:
    at = _page()
    assert env.searches == []
    assert [t.value for t in at.title] == ["Search"]
    _search(at, " wniosek ")
    assert [q for q, _ in env.searches] == ["wniosek"]


def test_the_search_box_keeps_its_identity_after_a_submit(env: Env) -> None:
    """A new widget id makes the browser drop the next text that the user types."""
    at = _page()
    before = at.text_input[0].id
    _search(at, "alimony")
    assert at.text_input[0].id == before
    _search(at, "tax")
    assert at.text_input[0].id == before
    assert at.text_input[0].value == "tax"


def test_hits_show_as_plain_text_with_a_link(env: Env) -> None:
    at = _search(_page(), "wniosek")
    texts = _texts(at)
    assert "**a**" in texts
    assert "<b>quote a</b>" in texts
    assert texts.count("Confidence: 0.80") == 2
    assert "sejm_eli | Ustawa | Family | Updated 2026-01-02" in texts
    links = [(b.proto.label, b.proto.url) for b in at.get("link_button")]
    assert ("Source", "https://example.org/a") in links
    assert not at.warning
    assert not at.error


def test_facets_show_counts_of_approved_documents(env: Env) -> None:
    at = _page()
    boxes = {b.label: b.options for b in at.selectbox}
    assert boxes == {
        "Area of law": ["All", "Family (3)", "Taxes (1)"],
        "Document type": ["All", "Ustawa (4)"],
    }
    assert env.count_filters == [DocumentFilters(status="approved")]


def test_a_facet_choice_changes_the_results_without_a_new_submit(env: Env) -> None:
    at = _search(_page(), "wniosek")
    assert {"**a**", "**b**"} <= set(_texts(at))
    at.selectbox[0].select("taxes")
    _run(at)
    assert "**a**" not in _texts(at)
    assert "**b**" in _texts(at)
    query, filters = env.searches[-1]
    assert (query, filters.area, filters.doc_type) == ("wniosek", "taxes", None)


def test_dates_narrow_the_search_together_with_a_facet(env: Env) -> None:
    at = _search(_page(), "wniosek")
    at.selectbox[0].select("taxes")
    at.date_input[0].set_value(date(2026, 1, 2))
    at.date_input[1].set_value(date(2026, 1, 3))
    _run(at)
    filters = env.searches[-1][1]
    assert filters.area == "taxes"
    assert filters.updated_from == datetime(2026, 1, 2, tzinfo=UTC)
    assert filters.updated_before == datetime(2026, 1, 4, tzinfo=UTC)
    assert len(env.saved) == 1
    assert "Not the date of the law." in [c.value for c in at.caption][-1]


def test_dates_in_the_wrong_order_run_no_search(env: Env) -> None:
    at = _search(_page(), "wniosek")
    at.date_input[0].set_value(date(2026, 1, 3))
    at.date_input[1].set_value(date(2026, 1, 2))
    before = len(env.searches)
    _run(at)
    assert _errors(at) == ["The first date must not be after the last date."] * 2
    assert len(env.searches) == before


def test_a_chosen_facet_stays_when_its_count_is_gone(env: Env) -> None:
    at = _page()
    at.selectbox[0].select("taxes")
    env.counts = [FacetCount("area", "family", 3)]
    _search(at, "wniosek")
    assert at.selectbox[0].value == "taxes"
    assert "Taxes (0)" in at.selectbox[0].options
    assert env.searches[-1][1].area == "taxes"


def test_filters_are_behind_one_button_beside_the_results(env: Env) -> None:
    at = _search(_page(), "wniosek")
    popover = next(node for node in at.main if node.type == "popover")
    assert [box.label for box in popover.selectbox] == ["Area of law", "Document type"]
    assert not at.sidebar.selectbox
    assert "Clear filters" not in [b.label for b in at.button]


def test_clear_filters_searches_again_without_them(env: Env) -> None:
    at = _search(_page(), "wniosek")
    at.selectbox[0].select("taxes")
    at.date_input[0].set_value(date(2026, 1, 2))
    _run(at)
    assert "Active filters: Area of law: Taxes · Updated here from 2026-01-02" in _texts(at)
    at.button(key="search_clear").click()
    _run(at)
    assert env.searches[-1] == ("wniosek", DocumentFilters())
    assert at.selectbox[0].value is None
    assert at.date_input[0].value is None
    assert not any(t.startswith("Active filters:") for t in _texts(at))


def test_a_blank_query_is_said_below_the_box(env: Env) -> None:
    nodes = list(_search(_page(), " ").main)
    at_error = next(i for i, node in enumerate(nodes) if node.type == "error")
    assert nodes[at_error - 1].type == "text_input"  # the button is labelled "Search" too


def _notices(at: AppTest) -> list[str]:
    return [c.value for c in at.caption if "legal advice" in c.value]


@pytest.mark.parametrize("hits", [[_hit("a")], [_hit("a", score=0.2)], []])
def test_every_answer_and_refusal_shows_the_notice(env: Env, hits: list[SearchHit]) -> None:
    env.hits = hits
    assert _notices(_page()) == [NOT_LEGAL_ADVICE_NOTICE]  # under the title, before a question
    assert _notices(_search(_page(), "wniosek")) == [NOT_LEGAL_ADVICE_NOTICE]


def test_weak_hits_show_a_refusal_without_sources(env: Env) -> None:
    env.hits = [_hit("a", score=0.2)]
    at = _search(_page(), "wniosek")
    assert "No reliable answer." in _texts(at)
    assert not any("quote" in t for t in _texts(at))
    assert not at.markdown


def test_a_link_that_is_not_https_shows_as_text(env: Env) -> None:
    document = FoundDocument("a", "T", "src", "http://example.org/a", WHEN)
    env.hits = [SearchHit(document, "q", 0.8)]
    at = _search(_page(), "wniosek")
    assert "Source: http://example.org/a" in _texts(at)
    assert not at.markdown


def test_only_a_submit_saves_the_history(env: Env) -> None:
    at = _search(_page(), "wniosek")
    at.selectbox[0].select("taxes")
    _run(at)
    assert len(env.searches) == 2
    ((user_id, question, result),) = env.saved
    assert (user_id, question) == ("u1", "wniosek")
    assert isinstance(result, Answer)


def test_a_refusal_is_saved(env: Env) -> None:
    env.hits = []
    _search(_page(), "wniosek")
    assert isinstance(env.saved[0][2], NoReliableAnswer)


@pytest.mark.parametrize("error", [AnswerStoreError("save", "23503"), RuntimeError("secret")])
def test_a_failed_save_keeps_the_answer(
    env: Env, caplog: pytest.LogCaptureFixture, error: Exception
) -> None:
    env.save_error = error
    at = _search(_page(), "wniosek")
    assert _errors(at) == ["History not saved."]
    assert "**a**" in _texts(at)
    assert "secret" not in caplog.text


def test_a_wiring_failure_shows_the_fixed_text(env: Env) -> None:
    with patch("ui.search_service.get_answer_service", side_effect=RuntimeError("secret")):
        at = _search(_page(), "wniosek")
    assert _errors(at) == ["Search is not available now. Try again later."]


def test_zero_hits_show_no_results_and_no_error(env: Env) -> None:
    env.hits = []
    at = _search(_page(), "wniosek")
    assert "No results." in _texts(at)
    assert not at.error
    assert not at.warning


def test_one_source_down_shows_a_warning_and_the_hits(env: Env) -> None:
    env.unavailable = frozenset({"vector"})
    at = _search(_page(), "wniosek")
    assert [w.value for w in at.warning] == [
        "One part of the search is not available now. Some results can be missing."
    ]
    assert "**a**" in _texts(at)


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (SearchUnavailableError("secret"), "Search is not available now. Try again later."),
        (RuntimeError("secret"), "Search is not available now. Try again later."),
        (ValueError("secret"), "Search text is not valid."),
    ],
)
def test_a_failed_search_shows_a_fixed_text(
    env: Env, caplog: pytest.LogCaptureFixture, error: Exception, message: str
) -> None:
    env.error = error
    at = _search(_page(), "wniosek")
    assert _errors(at) == [message]
    assert env.saved == []
    assert "No results." not in _texts(at)
    assert "secret" not in caplog.text
    assert "wniosek" not in caplog.text


def test_failed_counts_do_not_stop_the_search(env: Env) -> None:
    env.counts_error = RuntimeError("secret")
    at = _search(_page(), "wniosek")
    assert [e.value for e in at.error] == ["Filters cannot be read now."]
    assert "**a**" in _texts(at)


def test_a_blank_query_is_refused(env: Env) -> None:
    at = _search(_page(), "   ")
    assert _errors(at) == ["Enter search words."]
    assert env.searches == []


def test_too_many_searches_are_stopped(env: Env) -> None:
    env.throttled = True
    at = _search(_page(), "wniosek")
    assert _errors(at) == ["Too many searches in a short time. Try again later."]
    assert env.searches == []


def test_redis_down_stops_the_search(env: Env) -> None:
    env.redis_error = RedisError("secret")
    at = _search(_page(), "wniosek")
    assert _errors(at) == ["Search is not available now. Try again later."]
    assert env.searches == []


def test_another_user_does_not_see_the_last_search(env: Env) -> None:
    at = _search(_page(), "wniosek")
    at.selectbox[0].select("taxes")
    _run(at)
    env.searches.clear()
    at.session_state["user"] = {"id": "u2", "role": "user", "email": "v@x.com"}
    _run(at)
    assert env.searches == []
    assert at.selectbox[0].value is None


def test_another_user_does_not_get_the_dates(env: Env) -> None:
    at = _search(_page(), "wniosek")
    at.date_input[0].set_value(date(2026, 1, 2))
    _run(at)
    at.session_state["user"] = {"id": "u2", "role": "user", "email": "v@x.com"}
    _run(at)
    assert at.date_input[0].value is None


def test_no_user_or_no_tenant_shows_nothing(env: Env) -> None:
    assert not _page(user_id=None).title
    env.tenant = None
    at = _page()
    assert [e.value for e in (*at.error, *at.warning, *at.text)] == [NO_ACCESS_MESSAGE]
    assert env.count_filters == []


def test_local_version_opens_the_document_of_the_result(env: Env) -> None:
    with patch("streamlit.switch_page") as switch:
        at = _search(_page(), "wniosek")
        assert switch.call_count == 0
        at.button(key="search_local:1:b").click()
        _run(at)
    switch.assert_called_once_with("views/documents.py", query_params={"document": "b"})
    document_id, quote = at.session_state["documents_found"]
    assert document_id == "b"
    assert quote


_LINK = [("views/law.py", "Law on a date")]
_NOT_COVERED = "A law that is not listed here is not covered by Law on a date."


@pytest.mark.parametrize("hits", [[], [_hit("a", score=0.2)]])
def test_no_answer_lists_the_loaded_laws_and_links_law_on_a_date(
    env: Env, hits: list[SearchHit]
) -> None:
    env.hits = hits
    at = _search(_page(), "wniosek")
    texts = _texts(at)
    assert "Search looks only in approved documents." in texts
    assert "Kodeks cywilny: amendments included up to 2026-01-01" in texts
    assert _NOT_COVERED in texts
    assert env.links == _LINK
    assert not at.markdown


def test_an_answer_shows_no_guidance(env: Env) -> None:
    at = _search(_page(), "wniosek")
    assert _NOT_COVERED not in _texts(at)
    assert env.links == []


def test_no_loaded_law_is_said_and_not_linked(env: Env) -> None:
    env.hits, env.laws = [], []
    at = _search(_page(), "wniosek")
    assert "No law texts with dates are stored yet." in _texts(at)
    assert env.links == []
    assert not at.error


def test_an_unreadable_law_list_keeps_the_link(env: Env, caplog: pytest.LogCaptureFixture) -> None:
    env.hits, env.laws_error = [], RuntimeError("secret")
    at = _search(_page(), "wniosek")
    assert "The list of laws cannot be read now." in _texts(at)
    assert _NOT_COVERED not in _texts(at)
    assert env.links == _LINK
    assert _notices(at) == [NOT_LEGAL_ADVICE_NOTICE]
    assert "secret" not in caplog.text


def test_a_law_without_a_title_shows_its_key(env: Env) -> None:
    env.hits, env.laws = [], [("DU/2000/1", "", date(2026, 1, 1))]
    assert "DU/2000/1: amendments included up to 2026-01-01" in _texts(_search(_page(), "wniosek"))


def test_a_weak_match_warns_above_the_quotes_that_stay(env: Env) -> None:
    env.weak = True
    at = _search(_page(), "wniosek")
    assert [w.value for w in at.warning] == [WEAK_MATCH_NOTICE]
    assert any("quote a" in t.value for t in (*at.text, *at.markdown))
    assert _notices(at) == [NOT_LEGAL_ADVICE_NOTICE]
    assert env.saved[0][2].notice.startswith(WEAK_MATCH_NOTICE)


def test_a_weak_refusal_shows_no_second_warning(env: Env) -> None:
    env.weak = True
    env.hits = [_hit("a", score=0.2)]
    at = _search(_page(), "wniosek")
    assert not at.warning

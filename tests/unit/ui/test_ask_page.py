"""Ask page: answer, refusal, blank check, history, tenant check and the error map.

No database and no model. The page script runs in-process by AppTest, so the helpers
``_answer_store`` and ``_build_agent`` are faked one level down: ``get_store`` (their
only source of the stores) and the classes ``_build_agent`` constructs. ``llms`` holds one
entry per ``LLMClient`` built, so an empty list proves ``_build_agent`` did not run.
The real ``ActorThrottle`` counts in ``FakeRedis``, one instance per test.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, patch
from uuid import UUID, uuid4

import pytest
from fakes.valkey import FakeRedis
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy.exc import SQLAlchemyError
from streamlit.testing.v1 import AppTest

from agents.bureaucracy_assistant import (
    BureaucracyAssistantError,
    Checklist,
    QuestionTooLongError,
    Step,
)
from core.answers import MAX_QUESTION_LENGTH, AnswerStoreError, ProcedureRef, StoredAnswer
from core.citations import Answer, Citation, NoReliableAnswer
from core.law_versions.build import ArticleVersion, StartBasis, Status
from core.law_versions.search import LawHit
from core.notices import NOT_LEGAL_ADVICE_NOTICE, WEAK_MATCH_NOTICE
from core.procedures import Procedure, ProcedureSummary
from core.progress import Progress, ProgressStoreError, StepTick
from core.search.cited_answers import CitedAnswer
from core.search.hybrid import FoundDocument, SearchHit, SearchResult
from core.security import PrincipalRequiredError
from plugins.relational_db.schema_check import SchemaNotAtHeadError
from ui.components.checklist import CHANGED, OUTDATED
from ui.components.checklist import NOT_SAVED as TICK_NOT_SAVED
from ui.components.citations import PROCEDURE_DRAFT_NOTICE
from ui.components.erase_data import ERASED, FAILED
from ui.components.erase_data import QUESTION as ERASE_QUESTION
from ui.components.no_access import NO_ACCESS_MESSAGE

PAGE = str(Path(__file__).resolve().parents[3] / "src" / "ui" / "views" / "ask.py")
USER_ID = "00000000-0000-0000-0000-000000000042"
QUESTION = "How do I get a PESEL as a non-EU citizen?"
WHEN = datetime(2026, 1, 2, 3, 4, tzinfo=UTC)
BLANK = "Enter a question."
TOO_LONG = "The question is too long."
UNAVAILABLE = "The assistant is not available. Try again later."
WIRING = "Procedures cannot be read now."
THROTTLED = "Too many questions in a short time. Try again later."
LIMIT_DOWN = "Questions are not available now. Try again later."
QUOTA = 20
WINDOW = 3600
NOT_SAVED = "History not saved."
HISTORY_ERROR = "History cannot be read now."
NO_HISTORY = "No answers yet."
HINT = "A reliable answer is not available. Ask the relevant office."
SECRET = "secret-sql http://internal"  # noqa: S105


def _citation(quote: str = "Quote one", url: str = "https://example.org/a") -> Citation:
    return Citation(source_url=url, quote=quote, confidence=0.8, law="Law A", document_id="k1")


def _answer(confidence: float = 0.8) -> Answer:
    return Answer((_citation(),), confidence, NOT_LEGAL_ADVICE_NOTICE)


def _refusal(*quotes: str) -> NoReliableAnswer:
    return NoReliableAnswer(tuple(_citation(q) for q in quotes), NOT_LEGAL_ADVICE_NOTICE)


def _checklist(title: str = "PESEL for non-EU citizens") -> Checklist:
    steps = (
        Step("k1", "Go to the office", "https://example.org/a", WHEN.date(), "Call the office"),
        Step("k2", "Bring the form", "http://example.org/b", WHEN.date(), "Ask at the desk"),
    )
    return Checklist("pesel", title, steps, "en", NOT_LEGAL_ADVICE_NOTICE, _answer(0.674), 3)


def _stored(
    question: str, result: Answer | NoReliableAnswer, procedure: ProcedureRef | None = None
) -> StoredAnswer:
    return StoredAnswer(uuid4(), USER_ID, question, result, WHEN, procedure)


class FakeAnswerStore:
    """Records ``save`` and ``list_for_user`` and raises the configured errors."""

    def __init__(self) -> None:
        self.entries: list[StoredAnswer] = []
        self.saved: list[tuple[str, str, object]] = []
        self.procedures: list[ProcedureRef | None] = []
        self.lists: list[tuple[str, int]] = []
        self.save_error: Exception | None = None
        self.list_error: Exception | None = None
        self.delete_error: Exception | None = None
        self.deleted: list[tuple[UUID, str]] = []

    def save(
        self, user_id: str, question: str, result: object, *, procedure: ProcedureRef | None = None
    ) -> None:
        self.saved.append((user_id, question, result))
        self.procedures.append(procedure)
        if self.save_error is not None:
            raise self.save_error

    def list_for_user(self, user_id: str, limit: int = 20) -> list[StoredAnswer]:
        self.lists.append((user_id, limit))
        if self.list_error is not None:
            raise self.list_error
        return self.entries[:limit]

    def delete(self, answer_id: UUID, user_id: str) -> bool:
        if self.delete_error is not None:
            raise self.delete_error
        self.deleted.append((answer_id, user_id))
        self.entries = [e for e in self.entries if e.id != answer_id]
        return True


class FakeProgressStore:
    """In-memory ``ProgressStore``. ``revision`` is the current revision of every procedure."""

    def __init__(self) -> None:
        self.ticks: dict[str, Progress] = {}
        self.revision = 3
        self.writes: list[tuple[str, ...]] = []
        self.write_error: Exception | None = None

    def list_for_user(self, user_id: str) -> Progress:
        progress = self.ticks.get(user_id, {})
        return {slug: dict(steps) for slug, steps in progress.items() if steps}

    def clear(self, user_id: str, slug: str) -> None:
        self.writes.append(("clear", user_id, slug))
        if self.write_error is not None:
            raise self.write_error
        self.ticks.get(user_id, {}).pop(slug, None)

    def confirm(self, user_id: str, slug: str, step_key: str, revision: int) -> bool:
        self.writes.append(("confirm", user_id, slug, step_key))
        if self.write_error is not None:
            raise self.write_error
        if revision != self.revision:
            return False
        self.put(user_id, slug, step_key, revision)
        return True

    def withdraw(self, user_id: str, slug: str, step_key: str) -> None:
        self.writes.append(("withdraw", user_id, slug, step_key))
        if self.write_error is not None:
            raise self.write_error
        self.ticks.get(user_id, {}).get(slug, {}).pop(step_key, None)

    def put(self, user_id: str, slug: str, step_key: str, revision: int = 3) -> None:
        steps = self.ticks.setdefault(user_id, {}).setdefault(slug, {})
        steps[step_key] = StepTick(revision, WHEN)


class FakeAgent:
    """Fake agent: records questions, returns ``result`` or raises ``error``."""

    def __init__(self) -> None:
        self.result: Checklist | NoReliableAnswer = _checklist()
        self.error: Exception | None = None
        self.questions: list[str] = []

    def answer(self, question: str) -> Checklist | NoReliableAnswer:
        self.questions.append(question)
        if self.error is not None:
            raise self.error
        return self.result


class FakeLLM:
    """Context manager that records enter and exit, like ``LLMClient``."""

    def __init__(self) -> None:
        self.entered = 0
        self.exited = 0

    def __enter__(self) -> FakeLLM:
        self.entered += 1
        return self

    def __exit__(self, *exc: object) -> None:
        self.exited += 1


class FakeStore:
    """Fake ``PostgreSQLStore``: hands out the answer store and a repository sentinel."""

    def __init__(self, answers: FakeAnswerStore) -> None:
        self.answers = answers
        self.answer_store_error: Exception | None = None
        self.repo_error: Exception | None = None
        self.answer_store_calls = 0
        self.progress = FakeProgressStore()
        self.progress_error: Exception | None = None
        # No law is loaded and no document found unless a test sets them.
        self.laws = MagicMock()
        self.laws.loaded.return_value = []
        self.reader = MagicMock()
        self.reader.documents.return_value = {}

    def law_version_store(self) -> MagicMock:
        return self.laws

    def search_reader(self) -> MagicMock:
        return self.reader

    def progress_store(self) -> FakeProgressStore:
        if self.progress_error is not None:
            raise self.progress_error
        return self.progress

    def answer_store(self) -> FakeAnswerStore:
        self.answer_store_calls += 1
        if self.answer_store_error is not None:
            raise self.answer_store_error
        return self.answers

    def procedure_repository(self) -> object:
        if self.repo_error is not None:
            raise self.repo_error
        return object()


@dataclass
class Env:
    store: FakeStore
    answers: FakeAnswerStore
    agent: FakeAgent
    llms: list[FakeLLM] = field(default_factory=list)
    tenant: str | None = "tenant-a"
    page_links: list[Any] = field(default_factory=list)
    procedures: dict[str, Procedure] = field(default_factory=dict)
    summaries: list[ProcedureSummary] = field(default_factory=list)
    summaries_error: Exception | None = None
    summary_reads: int = 0
    redis: FakeRedis = field(default_factory=FakeRedis)
    erased: list[object] = field(default_factory=list)
    erase_error: Exception | None = None
    downloads: list[dict[str, Any]] = field(default_factory=list)
    law_search: MagicMock = field(default_factory=MagicMock)
    documents: MagicMock = field(default_factory=lambda: _documents_service())
    settings: SimpleNamespace = field(
        default_factory=lambda: SimpleNamespace(
            min_confidence=0.5, ask_questions_max=QUOTA, ask_questions_window_seconds=WINDOW
        )
    )


def _documents_service() -> MagicMock:
    service = MagicMock()
    refusal = NoReliableAnswer((), NOT_LEGAL_ADVICE_NOTICE)
    service.evaluate.return_value = CitedAnswer(refusal, SearchResult(()))
    return service


def _fake_current_user() -> dict[str, Any] | None:
    import streamlit as st

    user = st.session_state.get("user")
    return None if user is None else dict(user)


@pytest.fixture
def env() -> Iterator[Env]:
    answers = FakeAnswerStore()
    state = Env(FakeStore(answers), answers, FakeAgent())

    def make_llm(settings: object) -> FakeLLM:
        llm = FakeLLM()
        state.llms.append(llm)
        return llm

    def list_procedures() -> list[ProcedureSummary]:
        state.summary_reads += 1
        if state.summaries_error is not None:
            raise state.summaries_error
        return state.summaries

    def erase_own_data(store: object) -> bool:
        state.erased.append(store)
        if state.erase_error is not None:
            raise state.erase_error
        return True

    with (
        patch("core.users.erase_own_data", erase_own_data),
        patch("ui.components.auth.get_current_user", _fake_current_user),
        patch("ui.components.auth.get_store", lambda: state.store),
        patch("ui.components.auth.get_redis", lambda: state.redis),
        patch("core.security.tenant.get_current_tenant", lambda: state.tenant),
        patch("config.settings.get_settings", lambda: state.settings),
        patch(
            "core.procedures.ProcedureService",
            lambda repo: SimpleNamespace(
                get_procedure=state.procedures.get, list_procedures=list_procedures
            ),
        ),
        patch(
            "agents.bureaucracy_assistant.lexical_retriever.LexicalRetriever", lambda s: object()
        ),
        patch("core.llm.client.LLMClient", make_llm),
        patch("ui.search_service.get_law_search", lambda: state.law_search),
        patch("ui.search_service.get_answer_service", lambda: state.documents),
        patch(
            "agents.bureaucracy_assistant.BureaucracyAssistantAgent",
            lambda retriever, service, llm, min_confidence: state.agent,
        ),
        patch("streamlit.page_link", lambda *a, **k: state.page_links.append((a, k))),
        patch("streamlit.download_button", lambda *a, **k: state.downloads.append(k)),
    ):
        yield state


def _page(*, signed_in: bool = True, user_id: str = USER_ID) -> AppTest:
    at = AppTest.from_file(PAGE)
    if signed_in:
        at.session_state["user"] = {"id": user_id, "role": "user", "email": "u@x.com"}
    at.run()
    assert not at.exception
    return at


def _ask(question: str = QUESTION, *, user_id: str = USER_ID) -> AppTest:
    return _ask_again(_page(user_id=user_id), question)


def _ask_again(at: AppTest, question: str = QUESTION) -> AppTest:
    """Submit *question* in the same browser session."""
    at.text_area[0].input(question)
    at.button[0].click()
    at.run()
    assert not at.exception
    return at


def _screen(at: AppTest) -> str:
    elements = [
        *at.markdown,
        *at.text,
        *at.code,
        *at.info,
        *at.success,
        *at.warning,
        *at.error,
        *at.caption,
    ]
    return " ".join([*(str(e.value) for e in elements), *(e.label for e in at.expander)])


def _texts(at: AppTest) -> list[str]:
    return [t.value for t in at.text]


def _errors(at: AppTest) -> list[str]:
    return [e.value for e in at.error]


def _legal_notices(at: AppTest) -> int:
    """Lines with the "not legal advice" text: the one under the title, never repeated."""
    return [c.value for c in at.caption].count(NOT_LEGAL_ADVICE_NOTICE)


# --- answer, refusal ------------------------------------------------------------


def test_answer_shows_checklist_confidence_source_and_notice(env: Env) -> None:
    at = _ask()
    texts = _texts(at)
    assert "PESEL for non-EU citizens" in texts
    assert texts.count("Confidence: 0.67") == 1
    assert "Go to the office" in texts
    assert "Verify with the office: Call the office" in texts
    assert "Verify with the office: Ask at the desk" in texts
    assert "[Source](https://example.org/a)" in [m.value for m in at.markdown]
    assert "Source: http://example.org/b" in texts
    assert _legal_notices(at) == 1
    assert env.agent.questions == [QUESTION]
    assert len(env.answers.saved) == 1
    assert env.answers.procedures == [ProcedureRef("pesel", 3)]
    assert (env.llms[0].entered, env.llms[0].exited) == (1, 1)


def test_refusal_shows_message_hint_and_no_sources_and_saves_one_row(env: Env) -> None:
    env.agent.result = _refusal("Closest one", "Closest two")
    at = _ask("should I sue my employer")
    texts = _texts(at)
    assert "No reliable answer." in texts
    assert HINT in texts
    assert "Closest one" not in texts
    assert "Closest two" not in texts
    assert all("[Source]" not in m.value for m in at.markdown)
    assert _legal_notices(at) == 1
    assert env.answers.saved == [(USER_ID, "should I sue my employer", env.agent.result)]
    assert env.answers.procedures == [None]


_COVERS = "Ask covers these procedures:"
_LINKS = [
    (("views/procedures.py",), {"label": "Procedures"}),
    (("views/law.py",), {"label": "Law on a date"}),
]


def _summary(slug: str, title: str, aliases: tuple[str, ...] = ("a",)) -> ProcedureSummary:
    return ProcedureSummary(slug=slug, title=title, revision=1, updated_at=WHEN, aliases=aliases)


def test_refusal_lists_the_covered_procedures_and_links_out(env: Env) -> None:
    env.agent.result = _refusal("Closest one")
    env.summaries = [
        _summary("pesel", "**PESEL** number"),
        _summary("silent", "Never matched", aliases=()),
    ]
    texts = _texts(_ask())
    assert _COVERS in texts
    assert "**PESEL** number" in texts
    assert "Never matched" not in texts
    assert "Closest one" not in texts
    assert env.page_links == _LINKS


def test_refusal_with_no_matchable_procedure_says_so(env: Env) -> None:
    env.agent.result = _refusal()
    env.summaries = [_summary("silent", "Never matched", aliases=())]
    texts = _texts(_ask())
    assert "Ask covers no procedure yet." in texts
    assert _COVERS not in texts
    assert env.page_links == _LINKS


def test_unreadable_procedure_list_keeps_the_links_and_saves_the_refusal(
    env: Env, caplog: pytest.LogCaptureFixture
) -> None:
    env.agent.result = _refusal()
    env.summaries_error = SQLAlchemyError(SECRET)
    at = _ask()
    assert "The list of procedures cannot be read now." in _texts(at)
    assert env.page_links == _LINKS
    assert len(env.answers.saved) == 1
    assert NO_HISTORY in _texts(at)
    assert SECRET not in _screen(at)
    assert SECRET not in caplog.text


def test_an_answer_shows_no_covered_list_and_no_links(env: Env) -> None:
    env.summaries = [_summary("pesel", "PESEL number")]
    assert _COVERS not in _texts(_ask())
    assert env.page_links == []


def test_save_gets_checklist_answer_and_session_user_id(env: Env) -> None:
    checklist = env.agent.result
    assert isinstance(checklist, Checklist)
    _ask()
    user_id, question, saved = env.answers.saved[0]
    assert saved is checklist.answer
    assert user_id == USER_ID
    assert question == QUESTION


def test_draft_notice_shows_with_the_steps(env: Env) -> None:
    at = _ask()
    assert PROCEDURE_DRAFT_NOTICE in [c.value for c in at.caption]
    assert [t.value for t in at.title] == ["What do you need to know?"]
    assert next(b.label for b in at.button) == "Find an answer"


def test_legal_notice_shows_before_the_first_answer(env: Env) -> None:
    at = _page()
    assert _texts(at) == [NO_HISTORY]
    assert _legal_notices(at) == 1


def test_legal_notice_shows_above_the_question_box(env: Env) -> None:
    kinds = [e.type for e in _page().main]
    notice = max(i for i, kind in enumerate(kinds) if kind == "caption" and i < kinds.index("form"))
    assert notice < kinds.index("form")


def test_legal_notice_stays_above_the_form_after_an_answer(env: Env) -> None:
    at = _ask()
    assert _legal_notices(at) == 1
    env.agent.result = _refusal()
    _ask_again(at)
    assert _legal_notices(at) == 1
    at.run()  # a plain rerun drops a live refusal and keeps the page notice
    assert _legal_notices(at) == 1


@pytest.mark.parametrize("question", ["", "   "])
def test_legal_notice_stays_after_a_blank_question(env: Env, question: str) -> None:
    assert _legal_notices(_ask(question)) == 1


def test_markup_in_question_and_title_shows_as_text(env: Env) -> None:
    question = "<b>PESEL</b> [x](http://evil) how?"
    env.agent.result = _checklist("**bold** <script>x</script>")
    env.answers.entries = [_stored(question, _answer())]
    at = _ask(question)
    texts = _texts(at)
    assert "**bold** <script>x</script>" in texts
    assert texts.count(question) == 1  # the history entry; the result does not echo it
    assert all(question not in m.value for m in at.markdown)
    assert all("<script>" not in e.label and "evil" not in e.label for e in at.expander)


# --- quota per user ---------------------------------------------------------------


def _use_quota(env: Env, count: int, user_id: str = USER_ID) -> None:
    env.redis.values[f"ask:question:{user_id}"] = count


def test_question_box_has_the_length_cap(env: Env) -> None:
    assert _page().text_area[0].proto.max_chars == MAX_QUESTION_LENGTH


def test_quota_counts_each_question_and_starts_one_window(env: Env) -> None:
    at = _ask()
    _ask_again(at)
    key = f"ask:question:{USER_ID}"
    assert env.redis.values == {key: 2}
    assert 0 < env.redis.ttl[key] - time.time() <= WINDOW


def test_last_question_of_the_quota_is_answered(env: Env) -> None:
    _use_quota(env, QUOTA - 1)
    at = _ask()
    assert _errors(at) == []
    assert env.agent.questions == [QUESTION]


def test_over_the_quota_shows_the_message_and_calls_no_agent_and_no_store(
    env: Env, caplog: pytest.LogCaptureFixture
) -> None:
    at = _page()
    _use_quota(env, QUOTA)
    stores, lists = env.store.answer_store_calls, len(env.answers.lists)
    with caplog.at_level(logging.INFO):
        _ask_again(at)
    assert _errors(at) == [THROTTLED]
    assert env.llms == []
    assert env.agent.questions == []
    assert env.answers.saved == []
    assert (env.store.answer_store_calls, len(env.answers.lists)) == (stores, lists)
    assert "ask question throttled" in caplog.text
    assert QUESTION not in caplog.text


def test_quota_is_per_user_and_not_per_session(env: Env) -> None:
    env.settings.ask_questions_max = 2
    first, second = _page(), _page()
    assert _errors(_ask_again(first)) == []
    assert _errors(_ask_again(second)) == []
    assert _errors(_ask_again(second)) == [THROTTLED]
    assert _errors(_ask_again(first)) == [THROTTLED]
    assert _errors(_ask(user_id="another-user")) == []
    assert len(env.agent.questions) == 3


def test_page_and_history_work_after_a_refused_question(env: Env) -> None:
    env.answers.entries = [_stored("Old question", _answer())]
    _use_quota(env, QUOTA)
    at = _ask()
    at.run()
    assert _errors(at) == []
    assert "Old question" in _texts(at)


@pytest.mark.parametrize("question", ["", "   "])
def test_blank_question_and_plain_rerun_do_not_count(env: Env, question: str) -> None:
    at = _ask(question)
    at.run()
    assert env.redis.values == {}


def test_failed_agent_call_counts(env: Env) -> None:
    env.agent.error = BureaucracyAssistantError()
    _ask()
    assert env.redis.values == {f"ask:question:{USER_ID}": 1}


def test_redis_error_fails_closed(env: Env, caplog: pytest.LogCaptureFixture) -> None:
    env.redis.error = RedisConnectionError(SECRET)
    with caplog.at_level(logging.INFO):
        at = _ask()
    assert _errors(at) == [LIMIT_DOWN]
    assert env.llms == []
    assert env.agent.questions == []
    assert env.answers.saved == []
    assert len(env.answers.lists) == 1  # the first run only
    assert "ask quota unavailable: ConnectionError" in caplog.text
    assert SECRET not in caplog.text


def test_bad_limit_setting_fails_closed(env: Env) -> None:
    del env.settings.ask_questions_max
    assert _errors(_ask()) == [LIMIT_DOWN]
    assert env.agent.questions == []


# --- blank question, plain rerun ------------------------------------------------


@pytest.mark.parametrize("question", ["", "     "])
def test_blank_question_shows_message_and_keeps_history(env: Env, question: str) -> None:
    env.answers.entries = [_stored("Old question", _answer())]
    at = _ask(question)
    assert _errors(at) == [BLANK]
    assert env.llms == []
    assert env.agent.questions == []
    assert env.answers.saved == []
    assert "Old question" in _texts(at)


def test_plain_rerun_shows_history_and_builds_no_agent(env: Env) -> None:
    env.answers.entries = [_stored("Old question", _answer()), _stored("Older", _refusal("c"))]
    at = _page()
    assert "Old question" in _texts(at)
    assert "Older" in _texts(at)
    assert env.llms == []
    assert env.agent.questions == []
    assert env.store.answer_store_calls == 1


def test_history_lists_newest_20(env: Env) -> None:
    env.answers.entries = [_stored(f"q{i}", _answer()) for i in range(25)]
    at = _page()
    assert env.answers.lists == [(USER_ID, 20)]
    assert len(at.expander) == 20


def test_history_empty_shows_no_answers_yet(env: Env) -> None:
    at = _page()
    assert _texts(at) == [NO_HISTORY]


def test_history_answer_entry_shows_time_kind_confidence_and_citations(env: Env) -> None:
    env.answers.entries = [_stored("Asked A", _answer(0.9))]
    at = _page()
    assert [e.label for e in at.expander] == ["2026-01-02 03:04 Answer"]
    texts = _texts(at)
    assert "Confidence: 0.90" in texts
    assert "Quote one" in texts
    assert "Law A" in texts
    assert HINT not in texts


def test_history_entry_shows_its_question_without_opening(env: Env) -> None:
    env.answers.entries = [_stored("Asked A", _answer(0.9))]
    at = _page()
    inside = [t.value for t in at.expander[0].text]
    assert "Asked A" in _texts(at)
    assert "Asked A" not in inside


def test_history_answer_entry_with_procedure_shows_slug_and_revision(env: Env) -> None:
    env.answers.entries = [_stored("Asked A", _answer(0.9), ProcedureRef("pesel", 3))]
    at = _page()
    assert "Procedure: pesel, revision 3" in _texts(at)


def test_history_answer_entry_without_procedure_shows_no_procedure_line(env: Env) -> None:
    env.answers.entries = [_stored("Asked A", _answer(0.9))]
    at = _page()
    assert not any(t.startswith("Procedure:") for t in _texts(at))


def test_history_refusal_entry_shows_hint_and_no_sources(env: Env) -> None:
    env.answers.entries = [_stored("Asked B", _refusal("Refusal quote"))]
    at = _page()
    assert [e.label for e in at.expander] == ["2026-01-02 03:04 No reliable answer"]
    texts = _texts(at)
    assert "Asked B" in texts
    assert "No reliable answer" in texts
    assert HINT in texts
    assert NOT_LEGAL_ADVICE_NOTICE in texts
    assert "Refusal quote" not in texts
    assert "Law A" not in texts
    assert all("[Source]" not in m.value for m in at.markdown)
    assert not any(t.startswith("Confidence:") for t in texts)


def test_history_entry_shows_its_stored_notice(env: Env) -> None:
    answer = Answer((_citation(),), 0.9, "Stored notice A")
    refusal = NoReliableAnswer((_citation("c"),), "Stored notice B")
    env.answers.entries = [_stored("Asked A", answer), _stored("Asked B", refusal)]
    texts = _texts(_page())
    assert "Stored notice A" in texts
    assert "Stored notice B" in texts


def test_history_shows_after_an_answer(env: Env) -> None:
    env.answers.entries = [_stored("Old question", _answer())]
    at = _ask()
    assert "Old question" in _texts(at)
    assert len(env.answers.lists) == 2  # the first run and the submit run


# --- tenant and sign-in ---------------------------------------------------------


def test_no_tenant_shows_no_access_view_before_history(env: Env) -> None:
    env.tenant = None
    at = _page()
    assert [w.value for w in at.warning] == [NO_ACCESS_MESSAGE]
    assert NO_HISTORY not in _screen(at)
    assert len(at.text_area) == 0
    assert env.store.answer_store_calls == 0
    assert env.answers.lists == []
    assert env.llms == []


def test_empty_tenant_shows_no_access_view_and_builds_nothing(env: Env) -> None:
    env.tenant = ""
    at = _page()
    assert [w.value for w in at.warning] == [NO_ACCESS_MESSAGE]
    assert env.store.answer_store_calls == 0
    assert env.llms == []


def test_unsigned_visitor_is_stopped(env: Env) -> None:
    at = _page(signed_in=False)
    assert len(at.text_area) == 0
    assert env.store.answer_store_calls == 0
    assert len(at.title) == 0


# --- error map ------------------------------------------------------------------


def test_too_long_question_caught_before_assistant_error(env: Env) -> None:
    env.agent.error = QuestionTooLongError()
    env.answers.entries = [_stored("Old question", _answer())]
    at = _ask()
    assert _errors(at) == [TOO_LONG]
    assert env.answers.saved == []
    assert env.llms[0].exited == 1
    assert "Old question" in _texts(at)


def test_llm_error_shows_not_available(env: Env) -> None:
    env.agent.error = BureaucracyAssistantError()
    at = _ask()
    assert _errors(at) == [UNAVAILABLE]
    assert env.answers.saved == []
    assert env.llms[0].exited == 1


@pytest.mark.parametrize("error", [RuntimeError, ValueError])
def test_unexpected_agent_error_shows_not_available(
    env: Env, error: type[Exception], caplog: pytest.LogCaptureFixture
) -> None:
    env.agent.error = error(SECRET)
    with caplog.at_level(logging.INFO):
        at = _ask()
    assert _errors(at) == [UNAVAILABLE]
    assert env.answers.saved == []
    assert env.llms[0].exited == 1
    assert f"assistant failed: {error.__name__}" in caplog.text
    assert SECRET not in caplog.text


@pytest.mark.parametrize(
    "error",
    [SQLAlchemyError("x"), RuntimeError("x"), ValueError("x"), SchemaNotAtHeadError("a", "b")],
)
def test_wiring_error_shows_procedures_cannot_be_read(env: Env, error: Exception) -> None:
    env.store.repo_error = error
    at = _ask()
    assert _errors(at) == [WIRING]
    assert env.agent.questions == []
    assert env.answers.saved == []
    assert env.llms == []


def test_store_wiring_error_on_plain_rerun(env: Env) -> None:
    env.store.answer_store_error = RuntimeError(SECRET)
    at = _page()
    assert _errors(at) == [WIRING]
    assert len(at.text_area) == 1  # the form is already on the screen
    assert env.llms == []
    assert NO_HISTORY not in _screen(at)


@pytest.mark.parametrize("error", [AnswerStoreError("save", "40001"), ValueError(SECRET)])
def test_save_error_keeps_checklist_and_adds_history_not_saved(
    env: Env, error: Exception, caplog: pytest.LogCaptureFixture
) -> None:
    env.answers.save_error = error
    with caplog.at_level(logging.INFO):
        at = _ask()
    assert _errors(at) == [NOT_SAVED]
    assert "PESEL for non-EU citizens" in _texts(at)
    assert _legal_notices(at) == 1
    assert type(error).__name__ in caplog.text
    if isinstance(error, AnswerStoreError):
        assert "save" in caplog.text


def test_history_error_shows_cannot_be_read_and_form_still_works(env: Env) -> None:
    env.answers.list_error = AnswerStoreError("list", "08006")
    at = _ask()
    assert _errors(at) == [HISTORY_ERROR]
    assert "PESEL for non-EU citizens" in _texts(at)
    assert len(at.text_area) == 1
    assert len(env.answers.saved) == 1


def test_no_tenant_on_save_shows_no_access_view(env: Env) -> None:
    env.answers.save_error = PrincipalRequiredError()
    at = _ask()
    assert [w.value for w in at.warning] == [NO_ACCESS_MESSAGE]
    assert NOT_SAVED not in _errors(at)
    assert len(env.answers.lists) == 1  # the first run only: st.stop() skips the submit's history


def test_no_raw_exception_text_on_screen_or_in_log(
    env: Env, caplog: pytest.LogCaptureFixture
) -> None:
    question = "private question text"
    env.agent.error = RuntimeError(SECRET)
    env.answers.list_error = AnswerStoreError("list", "08006")
    env.store.repo_error = None
    with caplog.at_level(logging.DEBUG):
        at = _ask(question)
        env.agent.error = None
        env.answers.save_error = ValueError(SECRET)
        at.text_area[0].input(question)
        at.button[0].click()
        at.run()
    assert "secret-sql" not in _screen(at)
    assert "internal" not in _screen(at)
    assert "secret-sql" not in caplog.text
    assert "http://internal" not in caplog.text
    assert question not in caplog.text
    assert caplog.text


# --- QA cases for the refusal without sources -----------------------------------


def test_qa_002_live_refusal_three_sources_no_quote_no_link(env: Env) -> None:
    env.agent.result = _refusal("Q1", "Q2", "Q3")
    at = _ask("What is the best pizza in Warsaw?")
    texts = _texts(at)
    assert not any(q in texts for q in ("Q1", "Q2", "Q3"))
    assert all("[Source]" not in m.value and "http" not in m.value for m in at.markdown)


def test_qa_004_live_refusal_zero_sources(env: Env) -> None:
    env.agent.result = _refusal()
    at = _ask("Hello?")
    texts = _texts(at)
    assert "No reliable answer." in texts
    assert HINT in texts
    assert _legal_notices(at) == 1
    assert all("[Source]" not in m.value for m in at.markdown)


def test_qa_005_history_refusal_with_citation_hides_it(env: Env) -> None:
    env.answers.entries = [_stored("Can I fly to Mars?", _refusal("Art. 5 text"))]
    at = _page()
    texts = _texts(at)
    assert [e.label for e in at.expander] == ["2026-01-02 03:04 No reliable answer"]
    assert "Can I fly to Mars?" in texts
    assert HINT in texts
    assert "Art. 5 text" not in texts
    assert all("example.org" not in m.value for m in at.markdown)


def test_qa_009_markup_in_refused_question_is_plain_text(env: Env) -> None:
    question = "<b>bold</b> **x** [link](http://evil.example)"
    env.agent.result = _refusal("c")
    env.answers.entries = [_stored(question, _refusal("c"))]
    at = _ask(question)
    assert all("evil.example" not in m.value for m in at.markdown)
    assert question in _texts(at)  # history entry shows it literally as text
    assert all("evil.example" not in e.label for e in at.expander)


def test_qa_010_repeated_refusal_submission(env: Env) -> None:
    env.agent.result = _refusal("c1", "c2")
    at = _ask("Off topic?")
    at.text_area[0].input("Off topic?")
    at.button[0].click()
    at.run()
    assert not at.exception
    texts = _texts(at)
    assert texts.count("No reliable answer.") == 1
    assert texts.count(HINT) == 1
    assert _legal_notices(at) == 1
    assert _errors(at) == []
    assert all("[Source]" not in m.value for m in at.markdown)
    assert len(env.answers.saved) == 2


def test_qa_012_history_refusal_and_answer_together(env: Env) -> None:
    env.answers.entries = [_stored("R", _refusal("rq")), _stored("A", _answer())]
    at = _page()
    links = [m.value for m in at.markdown if "[Source]" in m.value]
    assert len(links) == 1
    assert "rq" not in _texts(at)


# --- saved checklist progress -----------------------------------------------------

NO_PROGRESS = "Saved ticks cannot be read now."
SAVED = "Saved checklists"
YOUR_DATA = "Your data"


def _boxes(at: AppTest) -> list[bool]:
    return [bool(box.value) for box in at.checkbox]


def _tick(at: AppTest, index: int, value: bool = True) -> AppTest:
    box = at.checkbox[index]
    (box.check() if value else box.uncheck()).run()
    assert not at.exception
    return at


def _procedure(revision: int = 3, *keys: str) -> Procedure:
    step = {
        "text": "Stored step",
        "source_url": "https://example.org/a",
        "last_checked": "2026-01-02",
        "verify_with_office": "Call",
    }
    steps = [{"key": key, **step} for key in keys or ("k1", "k2")]
    data = {"schema_version": 1, "slug": "pesel", "title": "**Title**", "steps": steps}
    return Procedure.model_validate({**data, "revision": revision})


def test_checklist_has_one_open_box_and_the_check_date_per_step(env: Env) -> None:
    at = _ask()
    assert [box.label for box in at.checkbox] == ["Step 1 done", "Step 2 done"]
    assert _boxes(at) == [False, False]
    assert _texts(at).count("Last checked: 2026-01-02") == 2
    assert env.store.progress.writes == []
    assert SAVED not in [s.value for s in at.subheader]


def test_tick_is_saved_and_the_checklist_stays(env: Env) -> None:
    at = _tick(_ask(), 1)
    assert env.store.progress.writes == [("confirm", USER_ID, "pesel", "k2")]
    assert _boxes(at) == [False, True]
    assert "Go to the office" in _texts(at)
    assert "Ticked on 2026-01-02" in _texts(at)
    assert _errors(at) == []
    assert len(env.agent.questions) == 1  # no second agent call, no second answer row
    assert len(env.answers.saved) == 1
    assert env.redis.values == {f"ask:question:{USER_ID}": 1}


def test_untick_and_tick_again(env: Env) -> None:
    at = _tick(_tick(_tick(_ask(), 0), 0, False), 0)
    assert [w[0] for w in env.store.progress.writes] == ["confirm", "withdraw", "confirm"]
    assert _boxes(at) == [True, False]
    at.run()  # no late write from an old widget state
    assert len(env.store.progress.writes) == 3


def test_new_session_shows_the_ticks_under_saved_checklists(env: Env) -> None:
    _tick(_ask(), 0)
    env.procedures["pesel"] = _procedure()
    at = _page()
    assert [s.value for s in at.subheader] == [SAVED, YOUR_DATA]
    assert "Checklist pesel" in [e.label for e in at.expander]
    assert "1 of 2 steps ticked" in _texts(at)
    assert "**Title**" in _texts(at)
    assert _boxes(at) == [True, False]
    _tick(at, 1)
    assert "2 of 2 steps ticked" in _texts(at)


def test_the_checklist_on_the_screen_is_not_repeated_as_saved(env: Env) -> None:
    env.procedures["pesel"] = _procedure()
    at = _tick(_ask(), 0)
    assert len(at.checkbox) == 2
    assert SAVED not in [s.value for s in at.subheader]


def test_tick_of_an_older_revision_shows_procedure_changed(env: Env) -> None:
    env.store.progress.put(USER_ID, "pesel", "k1", revision=2)
    env.store.progress.put(USER_ID, "pesel", "gone", revision=2)
    env.procedures["pesel"] = _procedure()
    at = _page()
    assert _boxes(at) == [True, False]
    assert _texts(at).count(CHANGED) == 1
    assert "1 of 2 steps ticked" in _texts(at)
    _tick(_tick(at, 0, False), 0)
    assert CHANGED not in _texts(at)


def test_tick_of_a_step_shown_from_an_old_revision_is_refused(env: Env) -> None:
    at = _ask()
    env.store.progress.revision = 4
    _tick(at, 0)
    assert _errors(at) == [OUTDATED]
    assert list(at.checkbox) == []
    at.run()
    assert _errors(at) == []


def test_a_change_in_another_session_is_shown_and_not_undone(env: Env) -> None:
    at = _ask()
    env.store.progress.put(USER_ID, "pesel", "k1")
    at.run()
    assert _boxes(at) == [True, False]
    env.store.progress.withdraw(USER_ID, "pesel", "k1")
    env.store.progress.writes.clear()
    at.run()
    assert _boxes(at) == [False, False]
    assert env.store.progress.writes == []


@pytest.mark.parametrize("error", [ProgressStoreError("confirm", "08006"), ValueError(SECRET)])
def test_failed_tick_shows_a_message_and_the_stored_state(
    env: Env, error: Exception, caplog: pytest.LogCaptureFixture
) -> None:
    at = _ask()
    env.store.progress.write_error = error
    with caplog.at_level(logging.INFO):
        _tick(at, 0)
    assert _errors(at) == [TICK_NOT_SAVED]
    assert _boxes(at) == [False, False]
    at.run()  # the failed click is not tried again
    assert len(env.store.progress.writes) == 1
    assert SECRET not in caplog.text


def test_no_tenant_on_tick_shows_no_access_view(env: Env) -> None:
    at = _ask()
    env.store.progress.write_error = PrincipalRequiredError()
    _tick(at, 0)
    assert [w.value for w in at.warning] == [NO_ACCESS_MESSAGE]


def test_unreadable_ticks_keep_the_checklist_without_boxes(env: Env) -> None:
    env.store.progress_error = RuntimeError(SECRET)
    at = _ask()
    assert _errors(at) == [NO_PROGRESS]
    assert "Go to the office" in _texts(at)
    assert list(at.checkbox) == []
    assert len(env.answers.saved) == 1


def test_checklist_without_a_revision_has_no_boxes(env: Env) -> None:
    assert isinstance(env.agent.result, Checklist)
    env.agent.result = replace(env.agent.result, revision=None)
    assert list(_ask().checkbox) == []


def test_unreadable_procedure_keeps_the_page(env: Env) -> None:
    env.store.progress.put(USER_ID, "pesel", "k1")
    env.store.repo_error = RuntimeError(SECRET)
    at = _page()
    assert _errors(at) == [WIRING]
    assert NO_HISTORY in _texts(at)


def test_removed_procedure_is_skipped(env: Env) -> None:
    env.store.progress.put(USER_ID, "pesel", "k1")
    at = _page()
    assert list(at.checkbox) == []
    assert _errors(at) == []


def test_next_user_of_the_browser_session_sees_no_checklist_and_no_tick(env: Env) -> None:
    at = _tick(_ask(), 0)
    at.session_state["user"] = {"id": "another-user", "role": "user", "email": "o@x.com"}
    at.run()
    assert list(at.checkbox) == []
    assert "Go to the office" not in _texts(at)


def test_a_refusal_removes_the_old_checklist(env: Env) -> None:
    at = _ask()
    env.agent.result = _refusal()
    _ask_again(at)
    at.run()
    assert "Go to the office" not in _texts(at)


# --- erase own data -------------------------------------------------------------


def _click(at: AppTest, key: str) -> AppTest:
    at.button(key=key).click().run()
    assert not at.exception
    return at


def test_erase_needs_a_second_click(env: Env) -> None:
    at = _click(_page(), "erase_own_data")
    assert ERASE_QUESTION in _texts(at)
    assert env.erased == []
    _click(at, "cancel_erase_own_data")
    assert ERASE_QUESTION not in _texts(at)
    assert env.erased == []


def test_confirmed_erase_runs_once_and_drops_the_checklist(env: Env) -> None:
    at = _click(_ask(), "erase_own_data")
    assert "Go to the office" in _texts(at)
    _click(at, "confirm_erase_own_data")
    assert env.erased == [env.store]
    assert [s.value for s in at.success] == [ERASED]
    assert "Go to the office" not in _texts(at)
    assert ERASE_QUESTION not in _texts(at)
    at.run()
    assert env.erased == [env.store]
    assert list(at.success) == []


def test_failed_erase_says_so_and_keeps_the_checklist(
    env: Env, caplog: pytest.LogCaptureFixture
) -> None:
    env.erase_error = SQLAlchemyError(SECRET)
    at = _click(_ask(), "erase_own_data")
    with caplog.at_level(logging.INFO):
        _click(at, "confirm_erase_own_data")
    assert _errors(at) == [FAILED]
    assert list(at.success) == []
    assert "Go to the office" in _texts(at)
    assert "own data erasure failed: SQLAlchemyError" in caplog.text
    assert SECRET not in caplog.text


def test_open_erase_question_is_not_shown_to_the_next_user(env: Env) -> None:
    at = _click(_page(), "erase_own_data")
    at.session_state["user"] = {"id": "another-user", "role": "user", "email": "o@x.com"}
    at.run()
    assert ERASE_QUESTION not in _texts(at)
    assert "confirm_erase_own_data" not in [b.key for b in at.button]


# --- download ----------------------------------------------------------------------


def test_new_checklist_downloads_question_date_steps_links_and_notices(env: Env) -> None:
    _ask()
    (button,) = env.downloads
    data = button["data"]
    today = datetime.now(UTC).date().isoformat()
    assert button["file_name"] == f"ask-checklist-pesel-{today}.md"
    assert button["on_click"] == "ignore"
    assert f"Date: {today}" in data
    assert "Question: How do I get a PESEL as a non\\-EU citizen?" in data
    assert "# PESEL for non\\-EU citizens" in data
    assert "Confidence: 0.67" in data
    assert "1. Go to the office" in data
    assert "[Source](https://example.org/a)" in data
    assert "Source: http://example\\.org/b" in data
    assert "Verify with the office: Call the office" in data
    assert "Last checked: 2026\\-01\\-02" in data
    assert NOT_LEGAL_ADVICE_NOTICE.split(".")[0] in data
    assert "drafted by an AI" in data


def test_download_keeps_the_ask_date_and_question_after_a_rerun(env: Env) -> None:
    at = _ask()
    env.downloads.clear()
    at.run()
    (button,) = env.downloads
    assert "Question: How do I get a PESEL" in button["data"]


def test_saved_answer_downloads_stored_date_steps_and_procedure(env: Env) -> None:
    entry = _stored(QUESTION, _answer(), ProcedureRef("pesel", 3))
    env.answers.entries = [entry]
    _page()
    (button,) = env.downloads
    data = button["data"]
    assert button["file_name"] == "ask-checklist-pesel-2026-01-02.md"
    assert button["key"] == f"download/{entry.id}"
    assert "Date: 2026-01-02" in data
    assert "Procedure: pesel, revision 3" in data
    assert "1. Quote one" in data
    assert "[Source](https://example.org/a)" in data
    assert "drafted by an AI" in data


def test_refusal_has_no_download(env: Env) -> None:
    env.agent.result = _refusal("q")
    env.answers.entries = [_stored(QUESTION, _refusal("q"))]
    _ask()
    assert env.downloads == []


def test_download_text_cannot_become_markup_or_a_link(env: Env) -> None:
    env.agent.result = _checklist("**bold** <script>x</script>")
    _ask("[x](http://evil)\n# heading <b>")
    data = env.downloads[0]["data"]
    assert "<script>" not in data
    assert "<b>" not in data
    assert "[x](http" not in data
    assert "\n# heading" not in data


def test_saved_download_has_the_stored_notice_and_keeps_step_ten_in_its_item(env: Env) -> None:
    result = Answer(tuple(_citation(f"Step {n}") for n in range(1, 11)), 0.8, "Old notice")
    env.answers.entries = [_stored(QUESTION, result, ProcedureRef("pesel", 3))]
    _page()
    data = env.downloads[0]["data"]
    assert "Old notice" in data
    assert "10. Step 10\n\n    [Source]" in data


def test_saved_answer_shows_and_downloads_the_office_note_and_check_date(env: Env) -> None:
    citation = replace(_citation(), verify_with_office="**Call** <b>", last_checked=WHEN.date())
    env.answers.entries = [_stored(QUESTION, Answer((citation,), 0.8, NOT_LEGAL_ADVICE_NOTICE))]
    at = _page()
    assert "Verify with the office: **Call** <b>" in _texts(at)
    assert "Last checked: 2026-01-02" in _texts(at)
    (button,) = env.downloads
    assert "Verify with the office: \\*\\*Call\\*\\* &lt;b&gt;" in button["data"]
    assert "Last checked: 2026\\-01\\-02" in button["data"]


def test_old_saved_answer_has_no_office_note_or_check_date(env: Env) -> None:
    env.answers.entries = [_stored(QUESTION, _answer())]
    at = _page()
    assert not [t for t in _texts(at) if t.startswith(("Verify with the office:", "Last checked"))]
    (button,) = env.downloads
    assert "Last checked" not in button["data"]
    assert "Verify with the office:" not in button["data"]


# --- delete one item ------------------------------------------------------------


def _entry(env: Env, procedure: ProcedureRef | None = None) -> StoredAnswer:
    entry = _stored("Old question", _refusal(), procedure)
    env.answers.entries.append(entry)
    return entry


def test_delete_of_a_history_entry_needs_a_second_click(env: Env) -> None:
    entry = _entry(env)
    at = _click(_page(), f"delete/answer/{entry.id}")
    assert env.answers.deleted == []
    _click(at, f"cancel_delete/answer/{entry.id}")
    assert env.answers.deleted == []
    _click(at, f"delete/answer/{entry.id}")
    _click(at, f"confirm_delete/answer/{entry.id}")
    assert env.answers.deleted == [(entry.id, USER_ID)]
    assert "Old question" not in _screen(at)
    assert "Deleted." in [s.value for s in at.success]


def test_confirm_text_warns_about_ticks_only_with_a_procedure(env: Env) -> None:
    plain_entry = _entry(env)
    linked = _entry(env, ProcedureRef("pesel", 3))
    at = _click(_page(), f"delete/answer/{plain_entry.id}")
    assert not any("ticked steps" in t for t in _texts(at))
    _click(at, f"delete/answer/{linked.id}")
    assert any("ticked steps are deleted too" in t for t in _texts(at))


def test_failed_delete_says_so_without_the_error_text(env: Env) -> None:
    entry = _entry(env)
    env.answers.delete_error = SQLAlchemyError(SECRET)
    at = _click(_page(), f"delete/answer/{entry.id}")
    _click(at, f"confirm_delete/answer/{entry.id}")
    assert "The deletion failed. Try again later." in _errors(at)
    assert SECRET not in _screen(at)


def test_open_delete_question_is_not_shown_to_the_next_user(env: Env) -> None:
    entry = _entry(env)
    at = _click(_page(), f"delete/answer/{entry.id}")
    at.session_state["user"] = {"id": "other", "role": "user", "email": "o@x.com"}
    at.run()
    assert f"confirm_delete/answer/{entry.id}" not in [b.key for b in at.button]


@pytest.mark.parametrize(("slug", "kept"), [(None, True), ("other", True), ("pesel", False)])
def test_delete_drops_only_the_session_checklist_of_that_procedure(
    env: Env, slug: str | None, kept: bool
) -> None:
    entry = _entry(env, None if slug is None else ProcedureRef(slug, 3))
    at = _click(_ask(), f"delete/answer/{entry.id}")
    _click(at, f"confirm_delete/answer/{entry.id}")
    assert ("Go to the office" in _texts(at)) is kept


def test_delete_of_the_shown_checklist_clears_its_ticks_without_saving_them_again(
    env: Env,
) -> None:
    at = _tick(_ask(), 0)
    assert _boxes(at) == [True, False]
    _click(at, "delete/checklist/pesel")
    env.store.progress.writes.clear()
    _click(at, "confirm_delete/checklist/pesel")
    assert env.store.progress.writes == [("clear", USER_ID, "pesel")]
    assert env.store.progress.list_for_user(USER_ID) == {}
    assert env.answers.deleted == []


def test_delete_of_a_saved_checklist(env: Env) -> None:
    env.procedures["pesel"] = _procedure(3, "k1")
    env.store.progress.put(USER_ID, "pesel", "k1")
    at = _click(_page(), "delete/checklist/pesel")
    _click(at, "confirm_delete/checklist/pesel")
    assert env.store.progress.list_for_user(USER_ID) == {}
    assert "Saved checklists" not in [s.value for s in at.subheader]


# --- saved answers of an older revision -----------------------------------------

_NEWER = (
    "This answer uses an older version of the procedure. Revision 4 is approved now. "
    "Ask again to see the current steps."
)
_UNCHECKED = "Cannot check whether the procedure changed since this answer."


def _warnings(at: AppTest) -> list[str]:
    return [w.value for w in at.warning]


def _saved_with_revision(env: Env, revision: int) -> None:
    env.answers.entries = [_stored("Asked A", _answer(), ProcedureRef("pesel", revision))]


def test_history_entry_of_an_older_revision_warns_on_page_and_in_download(env: Env) -> None:
    _saved_with_revision(env, 3)
    env.summaries = [_summary("pesel", "PESEL").model_copy(update={"revision": 4})]
    at = _page()
    assert _warnings(at) == [_NEWER]
    assert "Revision 4 is approved now" in env.downloads[-1]["data"]


@pytest.mark.parametrize("current", [3, 2])
def test_history_entry_of_the_current_revision_does_not_warn(env: Env, current: int) -> None:
    _saved_with_revision(env, 3)
    env.summaries = [_summary("pesel", "PESEL").model_copy(update={"revision": current})]
    at = _page()
    assert _warnings(at) == []
    assert "approved now" not in env.downloads[-1]["data"]


def test_history_compares_only_the_same_procedure(env: Env) -> None:
    _saved_with_revision(env, 3)
    env.summaries = [_summary("other", "Other").model_copy(update={"revision": 9})]
    assert _warnings(_page()) == []


def test_history_says_when_the_revision_cannot_be_checked(env: Env) -> None:
    _saved_with_revision(env, 3)
    env.summaries_error = RuntimeError("db down")
    at = _page()
    assert _warnings(at) == [_UNCHECKED]
    assert "Procedure: pesel, revision 3" in _texts(at)


def test_history_without_procedure_reads_no_procedures(env: Env) -> None:
    env.answers.entries = [_stored("Asked A", _answer()), _stored("Asked B", _refusal())]
    assert _warnings(_page()) == []
    assert env.summary_reads == 0


def test_checklist_shows_the_note_about_a_missing_translation(env: Env) -> None:
    env.agent.result = replace(_checklist(), note="Part of this is Polish.")

    assert "Part of this is Polish." in _texts(_ask())
    assert "Part of this is Polish\\." in env.downloads[-1]["data"]


def test_saved_checklist_of_version_3_is_english_with_a_note(env: Env) -> None:
    _tick(_ask(), 0)
    old = _procedure()
    steps = [
        step.model_dump() | {"translations": {"en": {"text": f"English {step.key}"}}}
        for step in old.steps
    ]
    env.procedures["pesel"] = Procedure.model_validate(
        old.model_dump() | {"schema_version": 3, "steps": steps}
    )
    texts = _texts(_page())
    assert "English k1" in texts
    assert any("not translated yet" in t for t in texts)


# --- one box: the three groups ----------------------------------------------------------

STEPS, LAW, DOCUMENTS = "Steps to follow", "What the law says", "Documents"
NO_DOCUMENT = "No approved document answers this with enough confidence."
UNTIL, OLDEST = date(2025, 10, 7), date(2024, 6, 10)
LOADED = [
    ("DU/1964/93", "Kodeks cywilny", UNTIL),
    ("DU/1974/141", "Kodeks pracy", OLDEST),
]
UPDATED = datetime(2026, 5, 1, tzinfo=UTC)


def _found_document(updated: datetime = UPDATED) -> FoundDocument:
    return FoundDocument("d1", "Rules **of** PESEL", "gov.pl", "https://gov.pl/x", updated)


def _with_documents(
    env: Env, *, weak: bool = False, unavailable: frozenset[str] = frozenset()
) -> Answer:
    citation = Citation("https://gov.pl/x", "Quote of the page", 0.9, document_id="d1")
    found = SearchResult(
        (SearchHit(_found_document(), "Quote of the page", 0.9),), unavailable, weak
    )
    answer = Answer((citation,), 0.9, NOT_LEGAL_ADVICE_NOTICE)
    env.documents.evaluate.return_value = CitedAnswer(answer, found)
    env.store.reader.documents.return_value = {"d1": _found_document()}
    return answer


def _with_law(env: Env, *, hits: int = 1, status: Status = Status.VERIFIED) -> None:
    env.store.laws.loaded.return_value = LOADED
    env.store.laws.laws.return_value = [("DU/1964/93", "Kodeks cywilny")]
    env.law_search.search.return_value = [
        LawHit(
            "DU/1964/93",
            ArticleVersion(
                str(n),
                0,
                date(2020, 1, 1),
                None,
                f"Treść {n}",
                status,
                "DU/2020/1 art. 1",
                StartBasis.PARSED,
                "Kodeks cywilny",
            ),
            UNTIL,
            0.9,
            None,
        )
        for n in range(1, hits + 1)
    ]
    env.law_search.read.return_value = []


def _headings(at: AppTest) -> list[str]:
    return [s.value for s in at.subheader]


def _folded(at: AppTest) -> list[str]:
    """The folded labels without the Markdown escapes."""
    return [e.label.replace("\\", "") for e in at.expander]


def _button(at: AppTest, label: str) -> Any:
    return next(b for b in at.button if b.label == label)


def test_one_question_shows_steps_law_and_documents(env: Env) -> None:
    _with_law(env)
    _with_documents(env)
    at = _ask()
    assert _headings(at)[:3] == [STEPS, LAW, DOCUMENTS]
    assert "Art. 1 · Kodeks cywilny" in _folded(at)
    assert "Rules **of** PESEL · gov.pl" in _folded(at)
    assert any(r"\*\*of" in e.label for e in at.expander)  # a title is never Markdown
    assert "Treść 1" in _texts(at)
    assert "Quote of the page" in _texts(at)
    assert "Searched only: Kodeks cywilny. Other laws may apply." in _texts(at)
    assert "Not searched for this date: Kodeks pracy." in _texts(at)
    assert len(env.answers.saved) == 1
    assert env.answers.procedures == [ProcedureRef("pesel", 3)]
    assert len(env.llms) == 1  # the tie break of the procedures only; no written law text


def test_an_uncertain_wording_says_so_while_folded(env: Env) -> None:
    _with_law(env, status=Status.REVIEW)
    assert "Art. 1 · Kodeks cywilny · needs a check" in _folded(_ask())


def test_more_articles_show_after_a_click(env: Env) -> None:
    _with_law(env, hits=8)
    at = _ask()
    assert "Art. 7 · Kodeks cywilny" not in _folded(at)
    _button(at, "Show more (2)").click().run()
    assert "Art. 8 · Kodeks cywilny" in _folded(at)
    assert len(env.law_search.search.call_args_list) == 1  # kept, not searched again


def test_a_date_past_every_law_offers_two_days_and_saves_no_second_row(env: Env) -> None:
    _with_law(env)
    env.store.laws.laws.side_effect = lambda on: (
        [(key, title) for key, title, until in LOADED if on <= until]
    )
    at = _ask()
    assert f"Kodeks cywilny: {UNTIL}" in _texts(at)
    labels = [b.label for b in at.button]
    assert f"Show the law on {UNTIL}" in labels
    assert f"Show all laws on {OLDEST}" in labels
    assert env.law_search.search.call_count == 0
    _button(at, f"Show all laws on {OLDEST}").click().run()
    assert env.law_search.search.call_args.args[1] == OLDEST
    assert f"The law as it read on {OLDEST}." in _texts(at)
    # The case date stays: the page says which day the law is shown for, and offers the other.
    assert any(f"The law below is shown as on {OLDEST}." in w.value for w in at.warning)
    assert "Steps and documents are as they are now." not in " ".join(c.value for c in at.caption)
    labels = [b.label for b in at.button]
    assert f"Show the law on {UNTIL}" in labels
    assert f"Show all laws on {OLDEST}" not in labels
    assert f"Question: {QUESTION}" in _texts(at)
    assert len(env.answers.saved) == 1
    assert env.redis.get(f"ask:question:{USER_ID}") is not None


def test_one_offer_when_all_laws_end_on_one_day(env: Env) -> None:
    env.store.laws.loaded.return_value = LOADED[:1]
    env.store.laws.laws.return_value = []
    offers = [b.label for b in _ask().button if b.label.startswith("Show ")]
    assert offers == [f"Show the law on {UNTIL}"]


def test_a_date_before_every_text_offers_nothing(env: Env) -> None:
    env.store.laws.loaded.return_value = LOADED
    env.store.laws.laws.return_value = []
    at = _page()
    at.text_area[0].input(QUESTION)
    at.date_input[0].set_value(date(1950, 1, 1))
    at.button[0].click().run()
    assert "No loaded law has a wording for this date." in _texts(at)
    assert not [b for b in at.button if b.label.startswith("Show the law")]


def test_no_date_asks_nothing(env: Env) -> None:
    at = _page()
    at.text_area[0].input(QUESTION)
    at.date_input[0].set_value(None)
    at.button[0].click().run()
    assert "Enter the date of the case." in _errors(at)
    assert env.agent.questions == []


def test_no_article_found_says_so(env: Env) -> None:
    _with_law(env, hits=0)
    assert "No article close to the question was found for that date." in _texts(_ask())


def test_a_document_that_is_no_longer_readable_is_not_quoted(env: Env) -> None:
    _with_documents(env)
    at = _ask()
    env.store.reader.documents.return_value = {}
    at.run()
    assert "Quote of the page" not in _texts(at)
    assert NO_DOCUMENT in _texts(at)


def test_a_changed_document_is_not_quoted(env: Env) -> None:
    _with_documents(env)
    at = _ask()
    env.store.reader.documents.return_value = {"d1": _found_document(WHEN)}
    at.run()
    assert "Quote of the page" not in _texts(at)


def test_unreadable_documents_show_no_quote(env: Env) -> None:
    _with_documents(env)
    env.store.reader.documents.side_effect = OSError(SECRET)
    at = _ask()
    assert "The documents cannot be searched now. Try again later." in _errors(at)
    assert "Quote of the page" not in _texts(at)
    assert SECRET not in _screen(at)


def test_weak_and_partial_search_warn(env: Env) -> None:
    _with_documents(env, weak=True, unavailable=frozenset({"vector"}))
    warnings = [w.value for w in _ask().warning]
    assert WEAK_MATCH_NOTICE in warnings
    assert "One part of the search is not available now. Some results can be missing." in warnings


def test_document_quotes_are_saved_when_there_is_no_checklist(env: Env) -> None:
    env.agent.result = _refusal()
    answer = _with_documents(env)
    _ask()
    assert env.answers.saved == [(USER_ID, QUESTION, answer)]
    assert env.answers.procedures == [None]


def test_an_answer_with_articles_only_is_not_saved_as_a_refusal(env: Env) -> None:
    env.agent.result = _refusal()
    _with_law(env)
    _ask()
    assert env.answers.saved == []


@pytest.mark.parametrize("broken", ["agent", "law", "documents"])
def test_one_failed_part_keeps_the_others_and_saves_no_refusal(env: Env, broken: str) -> None:
    env.agent.result = _refusal()
    _with_law(env, hits=0)
    if broken == "agent":
        env.agent.error = RuntimeError(SECRET)
    elif broken == "law":
        env.law_search.search.side_effect = OSError(SECRET)
    else:
        env.documents.evaluate.side_effect = OSError(SECRET)
    at = _ask()
    assert _headings(at)[:3] == [STEPS, LAW, DOCUMENTS]
    assert env.answers.saved == []
    assert len(_errors(at)) == 1
    assert SECRET not in _screen(at)


def test_later_steps_are_folded_until_asked(env: Env) -> None:
    base = env.agent.result
    assert isinstance(base, Checklist)
    third = Step("k3", "Third step", "https://example.org/c", WHEN.date(), "Call")
    env.agent.result = replace(base, steps=(*base.steps, third))
    at = _ask()
    assert "Third step" not in _texts(at)
    _button(at, "Show all 3 steps").click().run()
    assert "Third step" in _texts(at)
    assert [c.label for c in at.checkbox][-1] == "Step 3 done"


def test_a_ticked_later_step_is_never_folded(env: Env) -> None:
    base = env.agent.result
    assert isinstance(base, Checklist)
    third = Step("k3", "Third step", "https://example.org/c", WHEN.date(), "Call")
    env.agent.result = replace(base, steps=(*base.steps, third))
    env.store.progress.put(USER_ID, "pesel", "k3")
    assert "Third step" in _texts(_ask())


def test_a_day_that_a_law_does_not_cover_is_not_offered_as_all_laws(env: Env) -> None:
    env.store.laws.loaded.return_value = LOADED
    env.store.laws.laws.return_value = []
    assert f"Show the law on {OLDEST}" in [b.label for b in _ask().button]


def test_a_refused_offer_says_so_and_keeps_the_page(env: Env) -> None:
    env.settings.ask_questions_max = 1
    env.store.laws.loaded.return_value = LOADED[:1]
    env.store.laws.laws.return_value = []
    at = _ask()
    _button(at, f"Show the law on {UNTIL}").click().run()
    assert THROTTLED in _errors(at)
    assert _headings(at)[:3] == [STEPS, LAW, DOCUMENTS]


@pytest.mark.parametrize("second", ["no date", "over quota"])
def test_an_old_answer_never_stands_under_a_new_question(env: Env, second: str) -> None:
    env.settings.ask_questions_max = 1
    at = _ask()
    at.text_area[0].input("Another question")
    if second == "no date":
        at.date_input[0].set_value(None)
    at.button[0].click().run()
    at.run()
    assert STEPS not in _headings(at)


def test_a_failed_offer_keeps_the_offers_and_says_so(env: Env) -> None:
    env.store.laws.loaded.return_value = LOADED[:1]
    env.store.laws.laws.return_value = []
    at = _ask()
    env.store.laws.laws.side_effect = OSError(SECRET)
    _button(at, f"Show the law on {UNTIL}").click().run()
    assert "The law texts cannot be searched now. Try again later." in _errors(at)
    assert f"Show the law on {UNTIL}" in [b.label for b in at.button]
    assert SECRET not in _screen(at)


@pytest.mark.parametrize("failure", [False, True])
def test_a_quote_that_fails_the_check_is_never_saved(env: Env, failure: bool) -> None:
    env.agent.result = _refusal()
    _with_documents(env)
    if failure:
        env.store.reader.documents.side_effect = OSError(SECRET)
    else:
        env.store.reader.documents.return_value = {}
    _ask()
    saved = [result for _, _, result in env.answers.saved]
    # A rejected quote leaves a refusal; a check that failed saves nothing at all.
    assert saved == ([] if failure else [NoReliableAnswer((), NOT_LEGAL_ADVICE_NOTICE)])


def test_only_the_quotes_that_pass_the_check_are_saved(env: Env) -> None:
    env.agent.result = _refusal()
    good = Citation("https://gov.pl/x", "Kept", 0.6, document_id="d1")
    gone = Citation("https://gov.pl/y", "Gone", 0.9, document_id="d2")
    other = FoundDocument("d2", "Other", "gov.pl", "https://gov.pl/y", UPDATED)
    hits = (SearchHit(_found_document(), "Kept", 0.6), SearchHit(other, "Gone", 0.9))
    answer = Answer((gone, good), 0.9, NOT_LEGAL_ADVICE_NOTICE)
    env.documents.evaluate.return_value = CitedAnswer(answer, SearchResult(hits))
    env.store.reader.documents.return_value = {"d1": _found_document()}
    _ask()
    assert env.answers.saved == [(USER_ID, QUESTION, Answer((good,), 0.6, NOT_LEGAL_ADVICE_NOTICE))]


def test_offers_stay_when_the_offered_day_has_no_wording(env: Env) -> None:
    env.store.laws.loaded.return_value = LOADED
    env.store.laws.laws.return_value = []
    at = _ask()
    _button(at, f"Show the law on {UNTIL}").click().run()
    # No law has a wording on any day here, and the other offer stays.
    assert f"Show the law on {OLDEST}" in [b.label for b in at.button]

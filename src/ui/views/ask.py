"""Ask page: a question gives a cited checklist or a refusal, saved and listed as history.

The agent runs in the request. The script body does the work after ``app.py`` signed the
user in (never a widget callback). Question text, titles and stored text can hold markup,
so they are shown with ``st.text``, never in a markdown label. Every failure shows one
fixed text. The log holds class names (and the store operation) only, never the question.

Each question counts against a quota per user in Redis before the agent runs. Over the quota,
or when Redis is down (fail closed), the run stops with no agent and no answer store call.
"""

from __future__ import annotations

import logging
from typing import Any

import streamlit as st

from agents.bureaucracy_assistant import (
    BureaucracyAssistantAgent,
    BureaucracyAssistantError,
    Checklist,
    QuestionTooLongError,
)
from agents.bureaucracy_assistant.lexical_retriever import LexicalRetriever
from config.settings import get_settings
from core.answers import (
    MAX_QUESTION_LENGTH,
    AnswerStore,
    AnswerStoreError,
    ProcedureRef,
    StoredAnswer,
)
from core.citations import NoReliableAnswer
from core.llm.client import LLMClient
from core.notices import NOT_LEGAL_ADVICE_NOTICE
from core.procedures import ProcedureService
from core.security import PrincipalRequiredError
from core.security.actor_throttle import ActorThrottle
from core.security.tenant import get_current_tenant
from ui.components.auth import get_current_user, get_redis, get_store
from ui.components.citations import PROCEDURE_DRAFT_NOTICE, show_citation, show_source
from ui.components.no_access import render_no_access

_log = logging.getLogger(__name__)

_HISTORY_LIMIT = 20
_BLANK = "Enter a question."
_TOO_LONG = "The question is too long."
_UNAVAILABLE = "The assistant is not available. Try again later."
_THROTTLE_PREFIX = "ask:question:"
_THROTTLED = "Too many questions in a short time. Try again later."
_LIMIT_DOWN = "Questions are not available now. Try again later."
_WIRING = "Procedures cannot be read now."
_NOT_SAVED = "History not saved."
_HISTORY_ERROR = "History cannot be read now."
_REFUSAL = "No reliable answer."
_REFUSAL_HINT = "A reliable answer is not available. Ask the relevant office."
_NO_HISTORY = "No answers yet."


def _answer_store() -> AnswerStore:
    return get_store().answer_store()


def _build_agent() -> tuple[BureaucracyAssistantAgent, LLMClient]:
    settings = get_settings()
    min_confidence = settings.min_confidence
    service = ProcedureService(get_store().procedure_repository())
    llm = LLMClient(
        settings
    )  # lazy httpx client: an error after this leaks nothing; `with llm:` closes it
    return BureaucracyAssistantAgent(LexicalRetriever(service), service, llm, min_confidence), llm


def _wiring_failed(exc: Exception) -> None:
    _log.error("ask wiring failed: %s", type(exc).__name__)
    st.error(_WIRING)
    st.stop()


def _store_or_stop() -> AnswerStore:
    try:
        return _answer_store()
    except Exception as exc:
        _wiring_failed(exc)
        raise  # unreachable: st.stop() raises


def _show_checklist(result: Checklist) -> None:
    st.text(result.title)
    st.text(f"Confidence: {result.answer.confidence:.2f}")
    for step in result.steps:
        st.text(step.text)
        show_source(step.source_url)
        st.text("Verify with the office: " + step.verify_with_office)


def _show_refusal() -> None:
    st.text(_REFUSAL)
    st.text(_REFUSAL_HINT)


def _show_result(result: Checklist | NoReliableAnswer) -> None:
    if isinstance(result, Checklist):
        _show_checklist(result)
        st.info(result.notice)
    else:
        _show_refusal()
        st.info(result.notice)


def _call_agent(question: str) -> Checklist | NoReliableAnswer | None:
    """Run the agent; on failure show the fixed text and return None."""
    try:
        agent, llm = _build_agent()
    except Exception as exc:
        _wiring_failed(exc)
        return None
    try:
        with llm:
            return agent.answer(question)
    except QuestionTooLongError as exc:
        _log.error("question too long: %s", type(exc).__name__)
        st.error(_TOO_LONG)
    except BureaucracyAssistantError as exc:
        _log.error("assistant failed: %s", type(exc).__name__)
        st.error(_UNAVAILABLE)
    except Exception as exc:
        _log.error("assistant failed: %s", type(exc).__name__)
        st.error(_UNAVAILABLE)
    return None


def _save(
    answers: AnswerStore, user_id: str, question: str, result: Checklist | NoReliableAnswer
) -> None:
    saved = result.answer if isinstance(result, Checklist) else result
    procedure = (
        ProcedureRef(result.slug, result.revision)
        if isinstance(result, Checklist) and result.revision is not None
        else None
    )
    try:
        answers.save(user_id, question, saved, procedure=procedure)
    except PrincipalRequiredError as exc:
        _log.error("answer save failed: %s", type(exc).__name__)
        render_no_access()
        st.stop()
    except AnswerStoreError as exc:
        _log.error("answer save failed: %s %s", type(exc).__name__, exc.operation)
        st.error(_NOT_SAVED)
    except ValueError as exc:
        _log.error("answer save failed: %s", type(exc).__name__)
        st.error(_NOT_SAVED)


def _refuse(message: str) -> None:
    st.error(message)
    st.stop()


def _check_quota(user_id: str) -> None:
    """Count one question of the user; over the quota or on any limiter error, stop the run."""
    try:
        s = get_settings()
        limiter = ActorThrottle(
            get_redis(), s.ask_questions_max, s.ask_questions_window_seconds, _THROTTLE_PREFIX
        )
        allowed = limiter.hit(user_id)
    except Exception as exc:  # RedisError, or a bad setting: never let the question through
        _log.error("ask quota unavailable: %s", type(exc).__name__)
        _refuse(_LIMIT_DOWN)
        return
    if not allowed:
        _log.warning("ask question throttled user_id=%s", user_id, extra={"user_id": user_id})
        _refuse(_THROTTLED)


def _submit(answers: AnswerStore, user_id: str, question: str) -> None:
    result = _call_agent(question)
    if result is None:
        return
    _show_result(result)
    _save(answers, user_id, question, result)


def _show_entry(entry: StoredAnswer) -> None:
    result = entry.result
    kind = "No reliable answer" if isinstance(result, NoReliableAnswer) else "Answer"
    with st.expander(f"{entry.created_at:%Y-%m-%d %H:%M} {kind}"):
        st.text(entry.question)
        st.text(kind)
        if isinstance(result, NoReliableAnswer):
            st.text(_REFUSAL_HINT)
        else:
            st.text(f"Confidence: {result.confidence:.2f}")
            if entry.procedure is not None:
                st.text(f"Procedure: {entry.procedure.slug}, revision {entry.procedure.revision}")
            for citation in result.citations:
                show_citation(citation)
        st.text(result.notice)


def _show_history(answers: AnswerStore, user_id: str) -> None:
    try:
        entries = answers.list_for_user(user_id, _HISTORY_LIMIT)
    except (AnswerStoreError, ValueError) as exc:
        _log.error("history read failed: %s", type(exc).__name__)
        st.error(_HISTORY_ERROR)
        return
    if not entries:
        st.text(_NO_HISTORY)
    for entry in entries:
        _show_entry(entry)


def _form() -> tuple[bool, str]:
    with st.form("ask_form"):
        question: Any = st.text_area("Question", max_chars=MAX_QUESTION_LENGTH)
        submitted = st.form_submit_button("Ask")
    return bool(submitted), str(question)


def _page() -> None:
    user = get_current_user()
    if user is None:
        st.stop()
        return
    if not get_current_tenant():
        render_no_access()
        st.stop()
    st.title("Ask")
    st.info(PROCEDURE_DRAFT_NOTICE)
    # Also before the first answer: a reader must know this before the first question.
    st.info(NOT_LEGAL_ADVICE_NOTICE)
    submitted, question = _form()
    user_id = str(user["id"])
    asked = submitted and bool(question.strip())
    if submitted and not asked:
        st.error(_BLANK)
    if asked:
        _check_quota(user_id)
    answers = _store_or_stop()
    if asked:
        _submit(answers, user_id, question)
    _show_history(answers, user_id)


_page()

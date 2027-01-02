"""Ask page: a question gives a cited checklist or a refusal, saved and listed as history.

A live refusal lists the procedures that Ask covers and links to Search and Law on a date.

The agent runs in the request. The script body does the work after ``app.py`` signed the
user in (never a widget callback). Question text, titles and stored text can hold markup,
so they are shown with ``st.text``, never in a markdown label. Every failure shows one
fixed text. The log holds class names (and the store operation) only, never the question.

Each question counts against a quota per user in Redis before the agent runs. Over the quota,
or when Redis is down (fail closed), the run stops with no agent and no answer store call.

Each history entry shows its question. One from an older procedure revision than the
approved one says so, on the page and in its download. The check runs on each view; the
stored steps stay unchanged.

The last checklist stays in the session, so a tick (which reruns the page) does not remove
it. Ticks are stored per user and step. After a new login they show under "Saved checklists".

A checklist, new or in the history, can be downloaded as Markdown. A refusal cannot.

Each history entry and each saved checklist can be deleted alone, in two clicks.
The last section erases the stored answers and ticks of the signed-in user.
"""

from __future__ import annotations

import logging
from datetime import UTC, date, datetime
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
from core.citations import Answer, NoReliableAnswer
from core.llm.client import LLMClient
from core.notices import NOT_LEGAL_ADVICE_NOTICE
from core.procedures import Procedure, ProcedureService, shown, title_in
from core.security import PrincipalRequiredError
from core.security.actor_throttle import ActorThrottle
from core.security.tenant import get_current_tenant
from core.users import erase_own_data
from ui.components.auth import get_current_user, get_redis, get_store
from ui.components.checklist import (
    OUTDATED,
    Ticks,
    apply_changes,
    checklist_markdown,
    saved_answer_markdown,
    show_download,
    show_saved_office,
    show_steps,
)
from ui.components.citations import PROCEDURE_DRAFT_NOTICE, show_citation
from ui.components.delete_item import show_delete, show_delete_outcome
from ui.components.erase_data import show_erase_outcome, show_erase_panel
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
_COVERS = "Ask covers these procedures:"
_COVERS_NONE = "Ask covers no procedure yet."
_COVERS_DOWN = "The list of procedures cannot be read now."
_NO_HISTORY = "No answers yet."
_NEWER = (
    "This answer uses an older version of the procedure. Revision {} is approved now. "
    "Ask again to see the current steps."
)
_UNCHECKED = "Cannot check whether the procedure changed since this answer."
_NO_PROGRESS = "Saved ticks cannot be read now."
_SAVED_TITLE = "Saved checklists"
_DELETE_ANSWER = "Delete this saved answer? You cannot undo this."
_DELETE_LAST = "If it is your last answer for this procedure, its ticked steps are deleted too."
_DELETE_CHECKLIST = (
    "Delete the ticked steps of this checklist? Answers in the history stay. You cannot undo this."
)
# Session keys: (user id, last checklist, its question, the day it was asked), and the text
# of a failed tick for the next run.
_CHECKLIST_KEY = "ask_checklist"
_FLASH_KEY = "ask_flash"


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


def _show_checklist_download(result: Checklist, question: str, asked_on: date) -> None:
    data = checklist_markdown(
        result.title,
        result.steps,
        question=question,
        asked_on=asked_on,
        confidence=result.answer.confidence,
        note=result.note,
    )
    show_download(data, result.slug, asked_on, key="download/current")


def _show_checklist(result: Checklist, ticks: Ticks | None) -> None:
    st.text(result.title)
    st.text(f"Confidence: {result.answer.confidence:.2f}")
    if result.note is not None:
        st.text(result.note)
    show_steps(result.slug, result.revision, result.steps, ticks)


def _show_refusal() -> None:
    st.text(_REFUSAL)
    st.text(_REFUSAL_HINT)


def _show_covered() -> None:
    """After a refusal: what Ask can answer and where else to look. No source of the question."""
    try:
        service = ProcedureService(get_store().procedure_repository())
        # Ask matches by alias only: a procedure without one is never answered.
        titles = [
            title_in(p.title, p.translations, "en")  # the page is in English
            for p in service.list_procedures()
            if p.aliases
        ]
    except Exception as exc:  # never st.stop(): the refusal is saved after this
        _log.error("covered procedures unreadable: %s", type(exc).__name__)
        st.text(_COVERS_DOWN)
    else:
        st.text(_COVERS if titles else _COVERS_NONE)
        for title in titles:
            st.text(title)
    st.page_link("views/search.py", label="Search")
    st.page_link("views/law.py", label="Law on a date")


def _show_notice(notice: str) -> None:
    """A notice of the answer that the line under the title does not already give."""
    if notice != NOT_LEGAL_ADVICE_NOTICE:
        st.caption(notice)


def _show_result(result: Checklist | NoReliableAnswer, ticks: Ticks | None) -> None:
    if isinstance(result, Checklist):
        _show_checklist(result, ticks)
        _show_notice(result.notice)
    else:
        _show_refusal()
        _show_notice(result.notice)
        _show_covered()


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


def _load_ticks(user_id: str) -> Ticks | None:
    """Return the stored ticks; on failure show the fixed text and return None (no boxes)."""
    try:
        return Ticks(get_store().progress_store().list_for_user(user_id))
    except Exception as exc:
        _log.error("progress read failed: %s", type(exc).__name__)
        st.error(_NO_PROGRESS)
        return None


def _kept(user_id: str) -> tuple[Checklist, str, date] | None:
    """Return the last checklist of this session, never one of another user."""
    kept = st.session_state.get(_CHECKLIST_KEY)
    return kept[1:] if kept is not None and kept[0] == user_id else None


def _kept_checklist(user_id: str) -> Checklist | None:
    kept = _kept(user_id)
    return None if kept is None else kept[0]


def _ask(user_id: str, question: str) -> Checklist | NoReliableAnswer | None:
    """Replace the checklist of this session by the answer to *question*."""
    st.session_state.pop(_CHECKLIST_KEY, None)
    result = _call_agent(question)
    if isinstance(result, Checklist):
        st.session_state[_CHECKLIST_KEY] = (user_id, result, question, datetime.now(UTC).date())
    return result


def _save_ticks(user_id: str, ticks: Ticks) -> None:
    """Write the clicks of this run, then rerun: the next run shows the stored state."""
    try:
        problem = apply_changes(get_store().progress_store(), user_id, ticks.changes)
    except PrincipalRequiredError as exc:
        _log.error("tick save failed: %s", type(exc).__name__)
        render_no_access()
        st.stop()
        return
    if problem == OUTDATED:
        st.session_state.pop(_CHECKLIST_KEY, None)
    if problem is not None:
        st.session_state[_FLASH_KEY] = problem
    st.rerun()


def _drop_and_rerun(user_id: str, slug: str | None) -> None:
    """After a deletion: forget the checklist of this session if it is of that procedure."""
    kept = _kept_checklist(user_id)
    if kept is not None and kept.slug == slug:
        st.session_state.pop(_CHECKLIST_KEY, None)
    st.rerun()


def _show_delete_checklist(user_id: str, slug: str) -> None:
    if show_delete(
        user_id,
        "checklist",
        slug,
        label="Delete checklist",
        question=_DELETE_CHECKLIST,
        delete=lambda: get_store().progress_store().clear(user_id, slug),
    ):
        _drop_and_rerun(user_id, slug)


def _show_saved_checklist(user_id: str, procedure: Procedure, ticks: Ticks) -> None:
    done = ticks.progress[procedure.slug]
    count = sum(step.key in done for step in procedure.steps)
    # The label holds the slug (kebab case) and no count: a new label closes the expander.
    with st.expander(f"Checklist {procedure.slug}"):
        view = shown(procedure, "en")  # the page is in English
        st.text(view.title)
        if view.note is not None:
            st.text(view.note)
        st.text(f"{count} of {len(procedure.steps)} steps ticked")
        show_steps(procedure.slug, procedure.revision, view.steps, ticks)
        st.text(NOT_LEGAL_ADVICE_NOTICE)
        _show_delete_checklist(user_id, procedure.slug)


def _show_saved(user_id: str, ticks: Ticks, shown_slug: str | None) -> None:
    """Show the current steps of each procedure with ticks, except the one above."""
    slugs = [slug for slug in ticks.progress if slug != shown_slug]
    if not slugs:
        return
    st.subheader(_SAVED_TITLE)
    try:
        service = ProcedureService(get_store().procedure_repository())
        procedures = [service.get_procedure(slug) for slug in slugs]
    except Exception as exc:
        _log.error("saved checklists failed: %s", type(exc).__name__)
        st.error(_WIRING)
        return
    for procedure in procedures:
        if procedure is not None:
            _show_saved_checklist(user_id, procedure, ticks)


def _approved_revisions(entries: list[StoredAnswer]) -> dict[str, int] | None:
    """Slug to approved revision; ``None`` if unreadable. No read when no entry needs it."""
    if not any(e.procedure for e in entries):
        return {}
    try:
        service = ProcedureService(get_store().procedure_repository())
        return {p.slug: p.revision for p in service.list_procedures()}
    except Exception as exc:
        _log.error("procedure revisions unreadable: %s", type(exc).__name__)
        return None


def _version_warning(entry: StoredAnswer, approved: dict[str, int] | None) -> str | None:
    if entry.procedure is None:
        return None
    if approved is None:
        return _UNCHECKED
    current = approved.get(entry.procedure.slug, 0)
    return _NEWER.format(current) if current > entry.procedure.revision else None


def _show_saved_download(entry: StoredAnswer, result: Answer, warning: str | None) -> None:
    slug, revision = entry.procedure if entry.procedure is not None else (None, None)
    answered_on = entry.created_at.astimezone(UTC).date()
    data = saved_answer_markdown(
        result.citations,
        question=entry.question,
        answered_on=answered_on,
        confidence=result.confidence,
        notice=result.notice,
        slug=slug,
        revision=revision,
        warning=warning,
    )
    show_download(data, slug, answered_on, key=f"download/{entry.id}")


def _show_delete_entry(answers: AnswerStore, user_id: str, entry: StoredAnswer) -> None:
    slug = entry.procedure.slug if entry.procedure is not None else None
    if show_delete(
        user_id,
        "answer",
        str(entry.id),
        label="Delete",
        question=_DELETE_ANSWER if slug is None else f"{_DELETE_ANSWER} {_DELETE_LAST}",
        delete=lambda: answers.delete(entry.id, user_id),
    ):
        _drop_and_rerun(user_id, slug)


def _show_entry(
    answers: AnswerStore, user_id: str, entry: StoredAnswer, warning: str | None
) -> None:
    result = entry.result
    kind = "No reliable answer" if isinstance(result, NoReliableAnswer) else "Answer"
    # The question and the warning show without opening the entry. The question is never
    # in the expander label, which reads Markdown.
    st.text(entry.question)
    if warning is not None:
        st.warning(warning)
    with st.expander(f"{entry.created_at:%Y-%m-%d %H:%M} {kind}"):
        st.text(kind)
        if isinstance(result, NoReliableAnswer):
            st.text(_REFUSAL_HINT)
        else:
            st.text(f"Confidence: {result.confidence:.2f}")
            if entry.procedure is not None:
                st.text(f"Procedure: {entry.procedure.slug}, revision {entry.procedure.revision}")
            for citation in result.citations:
                show_citation(citation)
                show_saved_office(citation)
        st.text(result.notice)
        if isinstance(result, Answer):
            _show_saved_download(entry, result, warning)
        _show_delete_entry(answers, user_id, entry)


def _show_history(answers: AnswerStore, user_id: str) -> None:
    try:
        entries = answers.list_for_user(user_id, _HISTORY_LIMIT)
    except (AnswerStoreError, ValueError) as exc:
        _log.error("history read failed: %s", type(exc).__name__)
        st.error(_HISTORY_ERROR)
        return
    if not entries:
        st.text(_NO_HISTORY)
    approved = _approved_revisions(entries)
    for entry in entries:
        with st.container(border=True):
            _show_entry(answers, user_id, entry, _version_warning(entry, approved))


def _show_erase(user_id: str) -> None:
    """Show the erase panel; after an erasure also drop the checklist of this session."""
    if show_erase_panel(user_id, lambda: erase_own_data(get_store())):
        st.session_state.pop(_CHECKLIST_KEY, None)
        st.rerun()


def _form() -> tuple[bool, str]:
    with st.form("ask_form"):
        question: Any = st.text_area("Question", max_chars=MAX_QUESTION_LENGTH)
        blank = st.empty()
        submitted = st.form_submit_button("Ask", type="primary")
    if submitted and not str(question).strip():
        blank.error(_BLANK)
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
    show_erase_outcome()
    show_delete_outcome()
    st.caption(PROCEDURE_DRAFT_NOTICE)
    # Also before the first answer: a reader must know this before the first question.
    st.caption(NOT_LEGAL_ADVICE_NOTICE)
    submitted, question = _form()
    user_id = str(user["id"])
    asked = submitted and bool(question.strip())
    if asked:
        _check_quota(user_id)
    answers = _store_or_stop()
    result = _ask(user_id, question) if asked else _kept_checklist(user_id)
    if flash := st.session_state.pop(_FLASH_KEY, None):
        st.error(flash)
    ticks = _load_ticks(user_id)
    if result is not None:
        _show_result(result, ticks)
    if isinstance(result, Checklist) and ticks is not None and result.slug in ticks.progress:
        _show_delete_checklist(user_id, result.slug)
    if (kept := _kept(user_id)) is not None:
        _show_checklist_download(*kept)
    if asked and result is not None:
        _save(answers, user_id, question, result)
    if ticks is not None:
        _show_saved(user_id, ticks, result.slug if isinstance(result, Checklist) else None)
    _show_history(answers, user_id)
    if ticks is not None and ticks.changes:
        _save_ticks(user_id, ticks)
    _show_erase(user_id)


_page()

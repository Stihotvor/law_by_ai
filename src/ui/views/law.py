"""Law on a date: the articles as they read on the day, with progress while they are found.

Question and article texts can hold markup, so they are shown with ``st.text``. Nothing is
stored. Each question counts against a quota per user in Redis, and a limiter error refuses it.
The log holds class names only, never the question.
"""

from __future__ import annotations

import logging
from datetime import date, timedelta

import streamlit as st

from agents.law_versions.answer import (
    LANGUAGES,
    DatedAnswer,
    Step,
    Unwritten,
    answer_on_date,
)
from config.settings import get_settings
from core.answers import MAX_QUESTION_LENGTH
from core.law_versions.build import StartBasis, Status
from core.law_versions.search import InForce, LawHit
from core.llm.client import LLMClient
from core.notices import NOT_LEGAL_ADVICE_NOTICE
from core.security.actor_throttle import ActorThrottle
from ui.components.auth import get_current_user, get_redis, get_store
from ui.search_service import get_law_search

_log = logging.getLogger(__name__)

_THROTTLE_PREFIX = "law:question:"
_THROTTLED = "Too many questions in a short time. Try again later."
_LIMIT_DOWN = "Questions are not available now. Try again later."
_UNAVAILABLE = "The law texts cannot be searched now. Try again later."
_NO_VERSIONS = "No law texts with dates are stored yet."
_BLANK = "Enter a question and the date of the case."
_NOTHING = "No article close to the question was found for that date."
_SENT = "Your question is sent to the model server to write the text above the articles."
_TRANSITIONAL = "Transitional provisions can make another wording apply."
_STEPS = {
    Step.SEARCHING: "Searching the articles as they read on that day",
    Step.FOLLOWING: "Following the references to other articles",
    Step.WRITING: "Writing a short answer from the articles",
}
_UNWRITTEN = {
    Unwritten.ADVICE: "This asks for advice, so only the articles are shown.",
    Unwritten.UNCERTAIN: "No wording found is certain, so no text is written.",
    Unwritten.FAILED: "The model did not answer. The articles are below.",
    Unwritten.UNCITED: "The model text did not cite the articles, so it is not shown.",
}
_STATUS = {
    Status.UNVERIFIED: "Not yet confirmed by a consolidated text.",
    Status.REVIEW: "This wording is not certain and needs a check.",
}


def _check_quota(user_id: str) -> None:
    try:
        s = get_settings()
        allowed = ActorThrottle(
            get_redis(), s.ask_questions_max, s.ask_questions_window_seconds, _THROTTLE_PREFIX
        ).hit(user_id)
    except Exception as exc:  # never let the question through
        _log.error("law quota unavailable: %s", type(exc).__name__)
        st.error(_LIMIT_DOWN)
        st.stop()
        return
    if not allowed:
        st.error(_THROTTLED)
        st.stop()


def _answer(question: str, on: date, language: str) -> DatedAnswer | None:
    """Run the steps under a status box; on failure show the fixed text and return None."""
    settings = get_settings()
    try:
        with st.status(_STEPS[Step.SEARCHING]) as status:

            def show(step: Step) -> None:
                status.update(label=_STEPS[step])
                st.write(_STEPS[step])

            search = get_law_search()
            if settings.law_answers_written:
                with LLMClient(settings) as llm:
                    result = answer_on_date(search, llm, question, on, language, show)
            else:
                result = answer_on_date(search, None, question, on, language, show)
            count = f"Articles found: {len(result.hits)}, referred to: {len(result.linked)}"
            status.update(label=count, state="complete")
        return result
    except Exception as exc:
        _log.error("dated answer failed: %s", type(exc).__name__)
        st.error(_UNAVAILABLE)
        return None


def _show_hit(hit: LawHit | InForce, via: str = "") -> None:
    version = hit.version
    since = f"from {version.valid_from}"
    if version.start_basis == StartBasis.UNKNOWN:
        since = f"already on {version.valid_from}"
    # valid_to is the first day of the next wording.
    until = f" to {version.valid_to - timedelta(days=1)}" if version.valid_to else ""
    with st.container(border=True):
        st.text(f"Art. {version.article}, {hit.law_key}")
        if via:
            st.text(via)
        st.text(f"In force {since}{until}")
        if version.status in _STATUS:
            st.warning(_STATUS[version.status])
        st.text(version.text or "")
        st.link_button(
            "Official record of the act", f"https://api.sejm.gov.pl/eli/acts/{hit.law_key}"
        )


def _show(result: DatedAnswer) -> None:
    if not result.hits:
        st.text(_NOTHING)
        return
    if result.text is not None:
        st.text(result.text)
        for number, hit in enumerate(result.sources, start=1):
            st.text(f"[{number}] Art. {hit.version.article}, {hit.law_key}")
    elif result.unwritten is not None and result.unwritten in _UNWRITTEN:
        st.warning(_UNWRITTEN[result.unwritten])
    st.info(_TRANSITIONAL)
    for hit in result.hits:
        _show_hit(hit)
    if result.linked:
        st.subheader("Articles they refer to")
    for item in result.linked:
        _show_hit(item.wording, f"Referred to by Art. {item.via_article}, {item.via_law}")


def _page() -> None:
    user = get_current_user()
    if user is None:
        st.stop()
        return
    st.title("Law on a date")
    st.info(NOT_LEGAL_ADVICE_NOTICE)
    try:
        known_until = get_store().law_version_store().known_until()
    except Exception as exc:
        _log.error("law versions unreadable: %s", type(exc).__name__)
        st.error(_UNAVAILABLE)
        return
    if known_until is None:
        st.text(_NO_VERSIONS)
        return
    st.caption(f"Dates up to {known_until} can be asked.")
    written = get_settings().law_answers_written
    if written:
        st.caption(_SENT)
    with st.form("law_form"):
        question = st.text_area("Question", max_chars=MAX_QUESTION_LENGTH)
        on = st.date_input(
            "Date of the case", value=None, min_value=date(1945, 1, 1), max_value=known_until
        )
        language = "pl"
        if written:
            language = st.selectbox(
                "Answer language", list(LANGUAGES), format_func=lambda code: LANGUAGES[code]
            )
        submitted = st.form_submit_button("Find the law")
    if not submitted:
        return
    if not str(question).strip() or not isinstance(on, date):
        st.error(_BLANK)
        return
    _check_quota(str(user["id"]))
    result = _answer(str(question), on, str(language))
    if result is not None:
        _show(result)


_page()

"""Law on a date: the articles as they read on the day, with progress while they are found.

One tab answers a question, the other opens an article from the list of a law.

Question and article texts can hold markup, so they are shown with ``st.text``. Nothing is
saved. The last result stays in the browser session, for its user only, so that opening a
window keeps it on the screen. Each question counts against a quota per user in Redis, and a
limiter error refuses it.
The log holds class names only, never the question.
"""

from __future__ import annotations

import logging
import re
from datetime import date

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
from core.law_keys import article_key
from core.law_names import short_name
from core.law_versions.build import Status
from core.law_versions.search import InForce, LawHit
from core.llm.client import LLMClient
from core.notices import NOT_LEGAL_ADVICE_NOTICE
from core.security.actor_throttle import ActorThrottle
from ui.components.auth import get_current_user, get_redis, get_store
from ui.components.checklist import plain
from ui.components.law_card import (
    ABSENT,
    NO_TEXT,
    PARTLY,
    STATUS_TEXT,
    TRANSITIONAL,
    detail_lines,
    referred,
    scope_lines,
    show_card,
)
from ui.components.law_source import ACTS, FIRST_DAY, LINK_PARAMS, READ_TAB, official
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
_ONLY_LOADED = (
    "Only these laws are loaded. The page cannot tell which law your question needs, "
    "so check that it is listed."
)
_NONE_FOR_DATE = "No loaded law has a wording for this date."
# The session entry of the last result: (user id, result, day, laws searched, laws left out).
_LAST = "law_last_result"
_MORE = "law_show_more"
_NOT_STORED = "No wording of this article is stored for this date."
_NO_WORDING = "No wording of this law is stored for this date."
_TABS = ["Ask a question", READ_TAB]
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
_NO_ANSWER_IN_FILE = "The written answer on the page is not included."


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
            found = len(result.hits) + len(result.more)
            count = f"Articles found: {found}, referred to: {len(result.linked)}"
            status.update(label=count, state="complete")
        return result
    except Exception as exc:
        _log.error("dated answer failed: %s", type(exc).__name__)
        st.error(_UNAVAILABLE)
        return None


def _linked_article(known_until: date) -> tuple[str, str, date] | None:
    """``(law_key, article, day)`` of the address, or ``None`` when any part is bad."""
    law_key, article, day = (st.query_params.get(name, "") for name in LINK_PARAMS)
    try:
        article_key(law_key, article)
        on = date.fromisoformat(day)
    except ValueError:
        return None
    return (law_key, article, on) if FIRST_DAY <= on <= known_until else None


def _show_article(law_key: str, article: str, on: date, prefix: str = "") -> None:
    """One article as it read on *on*; *prefix* keeps the button keys of two places apart."""
    try:
        found = get_store().law_version_store().in_force([(law_key, article)], on)
    except Exception as exc:
        _log.error("article unreadable: %s", type(exc).__name__)
        st.error(_UNAVAILABLE)
        return
    st.text(f"The law as it read on {on}.")
    if not found:
        st.text(_NOT_STORED)
        return
    version = found[0].version
    if version.text is None:
        st.text(f"Art. {article}, {law_key}")
        st.text(NO_TEXT if version.status == Status.REVIEW else ABSENT)
        return
    st.caption(TRANSITIONAL)
    show_card(found[0], on, prefix=prefix)


def _fenced(text: str) -> str:
    """*text* as it is, in a code block that no backticks inside it can close."""
    longest = max((len(run) for run in re.findall("`+", text)), default=0)
    fence = "`" * max(3, longest + 1)
    return f"{fence}text\n{text}\n{fence}"


def _article_markdown(hit: LawHit | InForce, via: str = "") -> list[str]:
    name, *details = detail_lines(hit)
    act, what = official(hit)
    blocks = [f"## {plain(name)}", *(plain(line) for line in details)]
    blocks.append(plain(f"Amendments included up to {hit.known_until}"))
    if hit.version.status in STATUS_TEXT:
        blocks.append(f"**Warning:** {plain(STATUS_TEXT[hit.version.status])}")
    if via:
        blocks.append(plain(via))
    blocks.append(_fenced(hit.version.text or ""))
    blocks.append(plain(what))
    if act:
        links = f"[Official source]({ACTS}{act}/text.html) · [PDF]({ACTS}{act}/text.pdf)"
        blocks.append(links)
    return blocks


def _markdown(
    result: DatedAnswer,
    on: date,
    laws: list[tuple[str, str]],
    left_out: list[str],
    show_more: bool,
) -> str:
    """The result on screen as a file. The question and the written text are left out."""
    blocks = ["# Law on a date", plain(NOT_LEGAL_ADVICE_NOTICE)]
    blocks += [plain(line) for line in scope_lines(on, laws, left_out)]
    blocks.append(plain(TRANSITIONAL))
    if result.text is not None:
        blocks.append(plain(_NO_ANSWER_IN_FILE))
    if result.more and not show_more:
        count = len(result.more)
        blocks.append(plain(f"{count} more articles were found and are not in this file."))
    for hit in [*result.hits, *(result.more if show_more else ())]:
        blocks += _article_markdown(hit)
    for item in result.linked:
        blocks += _article_markdown(item.wording, referred(item))
    return "\n\n".join(blocks) + "\n"


def _show(result: DatedAnswer, on: date, laws: list[tuple[str, str]], left_out: list[str]) -> None:
    for line in scope_lines(on, laws, left_out):
        st.text(line)
    if not result.hits:
        st.text(_NOTHING)
        return
    if result.text is not None:
        st.text(result.text)
        for number, hit in enumerate(result.sources, start=1):
            st.text(f"[{number}] Art. {hit.version.article}, {hit.law_key}")
    elif result.unwritten is not None and result.unwritten in _UNWRITTEN:
        st.warning(_UNWRITTEN[result.unwritten])
    st.caption(TRANSITIONAL)
    st.download_button(
        "Download as Markdown",
        data=_markdown(result, on, laws, left_out, bool(st.session_state.get(_MORE))),
        file_name=f"law-on-{on.isoformat()}.md",
        mime="text/markdown",
        key="law_download",
        on_click="ignore",
        type="tertiary",
    )
    for hit in result.hits:
        show_card(hit, on)
    if result.more:
        if st.session_state.get(_MORE):
            for hit in result.more:
                show_card(hit, on)
        else:
            # A callback, so that the run after the click already shows the articles.
            st.button(
                f"Show more ({len(result.more)})",
                on_click=lambda: st.session_state.update({_MORE: True}),
            )
    if result.linked:
        st.subheader("Articles they refer to")
    for item in result.linked:
        show_card(item.wording, on, referred(item))


def _read_tab(known_until: date, loaded: list[tuple[str, str, date]]) -> None:
    """A law, a day and an article from the list; reads the database only."""
    laws = {key: (title, until) for key, title, until in loaded}
    # A choice replaces what the address names, as a new question does.
    law_key = st.selectbox(
        "Law",
        list(laws),
        index=None,
        format_func=lambda key: short_name(key, laws[key][0]),
        key="law_read_law",
        on_change=st.query_params.clear,
    )
    on = st.date_input(
        "Date to read the law on",
        value=None,
        min_value=FIRST_DAY,
        max_value=known_until,
        key="law_read_date",
        on_change=st.query_params.clear,
    )
    if law_key is None or not isinstance(on, date):
        return
    try:
        places = dict(get_store().law_version_store().contents(law_key, on))
    except Exception as exc:
        _log.error("law contents unreadable: %s", type(exc).__name__)
        st.error(_UNAVAILABLE)
        return
    if not places:
        until = laws[law_key][1]
        late = f" It includes amendments up to {until}." if on > until else ""
        st.text(_NO_WORDING + late)
        return
    article = st.selectbox(
        "Article",
        list(places),
        index=None,
        format_func=lambda n: f"Art. {n} · {places[n]}" if places[n] else f"Art. {n}",
        key=f"law_read_article:{law_key}",
        on_change=st.query_params.clear,
    )
    if article is not None:
        _show_article(law_key, article, on, "read:")


def _ask_tab(
    user_id: str, known_until: date, loaded: list[tuple[str, str, date]], linked: bool
) -> None:
    written = get_settings().law_answers_written
    if written:
        st.caption(_SENT)
    with st.form("law_form"):
        question = st.text_area("Question", max_chars=MAX_QUESTION_LENGTH)
        at_question = st.empty()
        on = st.date_input(
            "Date of the case", value=None, min_value=FIRST_DAY, max_value=known_until
        )
        at_date = st.empty()
        language = "pl"
        if written:
            language = st.selectbox(
                "Answer language", list(LANGUAGES), format_func=lambda code: LANGUAGES[code]
            )
        # The address then no longer names what is on the screen, so it is cleared.
        submitted = st.form_submit_button(
            "Find law", type="primary", on_click=st.query_params.clear
        )
    if submitted:
        st.session_state.pop(_LAST, None)
        st.session_state.pop(_MORE, None)
        if not str(question).strip() or not isinstance(on, date):
            (at_question if not str(question).strip() else at_date).error(_BLANK)
            return
        # Read first: a failure here must not cost a question or a model call.
        try:
            laws = get_store().law_version_store().laws(on)
        except Exception as exc:
            _log.error("law list unreadable: %s", type(exc).__name__)
            st.error(_UNAVAILABLE)
            return
        if not laws:
            st.error(_NONE_FOR_DATE)
            return
        _check_quota(user_id)
        result = _answer(str(question), on, str(language))
        if result is None:
            return
        searched = {key for key, _ in laws}
        left_out = [short_name(key, title) for key, title, _ in loaded if key not in searched]
        st.session_state[_LAST] = (user_id, result, on, laws, left_out)
    last = None if linked else st.session_state.get(_LAST)
    if last is not None and last[0] == user_id:
        _show(last[1], last[2], last[3], last[4])


def _page() -> None:
    user = get_current_user()
    if user is None:
        st.stop()
        return
    st.title("Law on a date")
    st.caption(NOT_LEGAL_ADVICE_NOTICE)
    try:
        known_until = get_store().law_version_store().known_until()
        loaded = get_store().law_version_store().loaded()
    except Exception as exc:
        _log.error("law versions unreadable: %s", type(exc).__name__)
        st.error(_UNAVAILABLE)
        return
    if known_until is None:
        st.text(_NO_VERSIONS)
        return
    st.text(_ONLY_LOADED)
    st.text(PARTLY)
    for key, title, until in loaded:
        st.text(f"{short_name(key, title)}: amendments included up to {until}")
    st.caption(f"Dates up to {known_until} can be asked.")
    linked = _linked_article(known_until)
    if linked:
        _show_article(*linked)
    ask, read = st.tabs(_TABS, key="law_tabs", on_change="rerun")
    # The second tab first: a refused question stops the script.
    with read:
        _read_tab(known_until, loaded)
    with ask:
        _ask_tab(str(user["id"]), known_until, loaded, linked is not None)


_page()

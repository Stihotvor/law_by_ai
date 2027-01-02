"""Search page: search box, filters and an answer with quotes of approved documents.

Titles and sources can hold markup, so they are shown with ``st.text``. Every failure shows
one fixed text. The log holds class names only, never the search text. The page never passes
a tenant id: the stores read it from the session context.

A submit saves the answer or the refusal to the history of the user. A facet choice searches
again and saves nothing.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from datetime import UTC, date
from typing import Any

import streamlit as st
from redis.exceptions import RedisError

from config.settings import get_settings
from core.citations import Citation, NoReliableAnswer
from core.documents import DocumentFilters, FacetCount, updated_range
from core.law_names import short_name
from core.notices import NOT_LEGAL_ADVICE_NOTICE, WEAK_MATCH_NOTICE
from core.search.cited_answers import CitedAnswer, CitedAnswerService
from core.search.errors import SearchUnavailableError
from core.search.hybrid import FoundDocument
from core.security.actor_throttle import ActorThrottle
from core.security.tenant import get_current_tenant
from data.models import DocumentStatus
from ui.components import updated_dates
from ui.components.area_labels import AREA_LABELS
from ui.components.auth import get_current_user, get_redis, get_store
from ui.components.citations import show_citation, show_official
from ui.components.filters import filters_button, show_active_filters
from ui.components.no_access import render_no_access
from ui.search_service import get_answer_service

_log = logging.getLogger(__name__)

_MAX_QUERY_CHARS = 200  # as the search box of the Documents page (core.documents)
_HITS = 10  # hits on the page; there is no paging
_THROTTLE_PREFIX = "search:query:"

_BLANK = "Enter search words."
_BAD_QUERY = "Search text is not valid."
_NO_RESULTS = "No results."
_REFUSAL = "No reliable answer."
_REFUSAL_HINT = "The documents do not answer this with enough confidence. Ask the relevant office."
_NOT_SAVED = "History not saved."
_UNAVAILABLE = "Search is not available now. Try again later."
_PARTIAL = "One part of the search is not available now. Some results can be missing."
_THROTTLED = "Too many searches in a short time. Try again later."
_NO_COUNTS = "Filters cannot be read now."
_FILTER_HINT = "The numbers count all approved documents with this value."
_APPROVED_ONLY = "Search looks only in approved documents."
_LAW_PAGE_HAS = "Law on a date has these laws:"
_NOT_COVERED = "A law that is not listed here is not covered by Law on a date."
_NO_LAWS = "No law texts with dates are stored yet."
_LAWS_DOWN = "The list of laws cannot be read now."

_QUERY = "search_query"
# A fixed key: without one, a new default value makes a new widget, and the browser drops the
# text that the user types next.
_BOX = "search_box"
_USER = "search_user"
_FROM = "search_updated_from"
_TO = "search_updated_to"
_FACET_LABELS = {"area": "Area of law", "jurisdiction": "Jurisdiction", "doc_type": "Document type"}


def _facet_key(field: str) -> str:
    return f"search_facet_{field}"


def _init_state(user_id: str) -> None:
    """Drop the search of another user who used this browser session."""
    if st.session_state.get(_USER) != user_id:
        for key in (_QUERY, _BOX, _FROM, _TO, *map(_facet_key, _FACET_LABELS)):
            st.session_state.pop(key, None)
        st.session_state[_USER] = user_id


def _fail(message: str, exc: Exception) -> None:
    _log.error("search page failed: %s", type(exc).__name__)
    st.error(message)


# --- facets -------------------------------------------------------------------------


def _counts() -> list[FacetCount]:
    """Count the approved documents per facet value; on failure show a text and go on."""
    approved = DocumentFilters(status=DocumentStatus.APPROVED.value)
    try:
        return list(get_store().facet_counts(filters=approved))
    except Exception as exc:
        _fail(_NO_COUNTS, exc)
        return []


def _option_label(field: str, value: str | None, count: int | None) -> str:
    if value is None:
        return "All"
    label = AREA_LABELS.get(value, value) if field == "area" else value
    return f"{label} ({count})" if count is not None else label


def _facet(field: str, counts: Iterable[FacetCount]) -> str | None:
    numbers = {c.value: c.count for c in counts if c.field == field}
    chosen = st.session_state.get(_facet_key(field))
    if chosen is not None and chosen not in numbers:
        numbers[chosen] = 0  # the last document with this value is gone; keep the choice
    if not numbers:
        return None
    options: list[str | None] = [None, *numbers]
    value: Any = st.selectbox(
        _FACET_LABELS[field],
        options,
        format_func=lambda v: _option_label(field, v, numbers.get(v) if v is not None else None),
        key=_facet_key(field),
    )
    return None if value is None else str(value)


def _day(label: str, key: str) -> date | None:
    return st.date_input(
        label,
        value=None,
        min_value=updated_dates.FIRST_DAY,
        max_value=updated_dates.LAST_DAY,
        format="YYYY-MM-DD",
        key=key,
    )


def _filters() -> DocumentFilters | None:
    """The chosen facets and dates; ``None`` when the dates are in the wrong order."""
    counts = _counts()
    with filters_button():
        values = {field: _facet(field, counts) for field in _FACET_LABELS}
        if counts:
            st.caption(_FILTER_HINT)
        first = _day(updated_dates.FROM_LABEL, _FROM)
        last = _day(updated_dates.TO_LABEL, _TO)
        dates_error = st.empty()
        st.caption(updated_dates.CAPTION)
    show_active_filters(_active_filters(values, first, last), _clear_filters, key="search_clear")
    try:
        updated_from, updated_before = updated_range(first, last)
    except ValueError:
        dates_error.error(updated_dates.BAD_ORDER)
        st.error(updated_dates.BAD_ORDER)  # the popover can be closed
        return None
    return DocumentFilters(
        area=values["area"],
        jurisdiction=values["jurisdiction"],
        doc_type=values["doc_type"],
        updated_from=updated_from,
        updated_before=updated_before,
    )


def _active_filters(
    values: dict[str, str | None], first: date | None, last: date | None
) -> list[str]:
    active = [
        f"{_FACET_LABELS[field]}: {_option_label(field, value, None)}"
        for field, value in values.items()
        if value is not None
    ]
    if first is not None:
        active.append(f"{updated_dates.FROM_LABEL} {first.isoformat()}")
    if last is not None:
        active.append(f"{updated_dates.TO_LABEL} {last.isoformat()}")
    return active


def _clear_filters() -> None:
    for key in (*map(_facet_key, _FACET_LABELS), _FROM, _TO):
        st.session_state[key] = None


# --- search -------------------------------------------------------------------------


def _allowed(user_id: str) -> bool:
    """Count one search; a Redis outage stops the search, like the Documents page."""
    s = get_settings()
    throttle = ActorThrottle(
        get_redis(),
        s.documents_search_throttle_max_hits,
        s.documents_search_throttle_window_s,
        _THROTTLE_PREFIX,
    )
    try:
        allowed = throttle.hit(user_id)
    except RedisError as exc:
        _fail(_UNAVAILABLE, exc)
        return False
    if not allowed:
        _log.warning("search throttled")
        st.error(_THROTTLED)
    return allowed


def _run(service: CitedAnswerService, query: str, filters: DocumentFilters) -> CitedAnswer | None:
    """Search and decide; on failure show the fixed text and return ``None``."""
    try:
        return service.evaluate(query, filters=filters, limit=_HITS)
    except ValueError as exc:
        _fail(_BAD_QUERY, exc)
    except SearchUnavailableError as exc:
        _fail(_UNAVAILABLE, exc)
    except Exception as exc:
        _fail(_UNAVAILABLE, exc)
    return None


def _details(document: FoundDocument) -> str:
    details = [document.source, document.doc_type, document.jurisdiction]
    if document.area is not None:
        details.append(AREA_LABELS.get(document.area, document.area))
    details.append("Updated " + document.last_updated.astimezone(UTC).strftime("%Y-%m-%d"))
    return " | ".join(d for d in details if d)


def _show_hit(number: int, citation: Citation, documents: dict[str, FoundDocument]) -> None:
    with st.container(border=True):
        show_citation(citation, score=True, source=False)
        document = documents.get(citation.document_id or "")
        if document is not None:
            st.text(_details(document))
        local, official, pdf = st.columns(3)
        if document is not None:
            # The id is in the key: a click on a result that moved opens no other document.
            key = f"search_local:{number}:{document.document_id}"
            if local.button("Local version", key=key):
                # The Documents page starts at the article that holds this quote.
                st.session_state["documents_found"] = (document.document_id, citation.quote)
                query = {"document": document.document_id}
                st.switch_page("views/documents.py", query_params=query)
        show_official(citation.source_url, official, pdf)


def _show_guidance() -> None:
    """After no results or a refusal: list the loaded laws and link to Law on a date."""
    st.text(_APPROVED_ONLY)
    try:
        laws = get_store().law_version_store().loaded()
    except Exception as exc:
        _log.error("law list unreadable: %s", type(exc).__name__)
        st.text(_LAWS_DOWN)
    else:
        if not laws:
            st.text(_NO_LAWS)
            return
        st.text(_LAW_PAGE_HAS)
        for key, title, until in laws:
            st.text(f"{short_name(key, title)}: amendments included up to {until}")
        st.text(_NOT_COVERED)
    st.page_link("views/law.py", label="Law on a date")


def _show_answer(answer: CitedAnswer) -> None:
    """Show every citation with its score, or a refusal without sources."""
    if answer.found.unavailable:
        st.warning(_PARTIAL)
    documents = {hit.document.document_id: hit.document for hit in answer.found.hits}
    if not answer.found.hits:
        st.text(_NO_RESULTS)
        _show_guidance()
    elif isinstance(answer.result, NoReliableAnswer):
        st.text(_REFUSAL)
        st.text(_REFUSAL_HINT)
        _show_guidance()
    else:
        if answer.found.weak:
            st.warning(WEAK_MATCH_NOTICE)
        for number, citation in enumerate(answer.result.citations):
            _show_hit(number, citation, documents)


def _save(service: CitedAnswerService, user_id: str, query: str, answer: CitedAnswer) -> None:
    try:
        service.save(user_id, query, answer)
    except Exception as exc:
        _fail(_NOT_SAVED, exc)


def _form() -> bool:
    """Show the search box; a submit stores the query for later reruns and returns True."""
    with st.form("search_form"):
        text: Any = st.text_input(
            "Search",
            value=st.session_state.get(_QUERY, ""),
            max_chars=_MAX_QUERY_CHARS,
            key=_BOX,
        )
        blank = st.empty()
        submitted = st.form_submit_button("Search", type="primary")
    if submitted:
        st.session_state[_QUERY] = str(text).strip()
        if not st.session_state[_QUERY]:
            blank.error(_BLANK)
    return bool(submitted)


def _page() -> None:
    user = get_current_user()
    if user is None:
        st.stop()
        return
    if not get_current_tenant():
        render_no_access()
        st.stop()
    user_id = str(user["id"])
    _init_state(user_id)
    st.title("Search")
    st.caption(NOT_LEGAL_ADVICE_NOTICE)
    submitted = _form()
    filters = _filters()
    query = st.session_state.get(_QUERY, "")
    if filters is None or not query or not _allowed(user_id):
        return
    try:
        service = get_answer_service()
    except Exception as exc:
        _fail(_UNAVAILABLE, exc)
        return
    answer = _run(service, query, filters)
    if answer is None:
        return
    _show_answer(answer)
    if submitted:
        _save(service, user_id, query, answer)


_page()

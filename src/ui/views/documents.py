"""Documents page, list part: search, source and status filters, paging, table.

The script body does the work after ``app.py`` signed the user in (never a widget
callback). Titles and sources can hold markup, so the table shows them as data. Every
failure shows one fixed text. The log holds class names only, never the search text.
The page never passes a tenant id: the store reads it from the session context.
"""

from __future__ import annotations

import logging
from datetime import UTC
from typing import Any

import streamlit as st

from core.documents import MAX_OFFSET, DocumentPage, DocumentSummary
from core.security.tenant import get_current_tenant
from ui.components.auth import get_current_user, get_store
from ui.components.no_access import render_no_access

_log = logging.getLogger(__name__)

_PAGE_SIZE = 20
_TITLE = "Documents"
_CAPTION = "Filters: source and status. Legal area filters come later."
_UNREADABLE = "Documents cannot be read now."
_BAD_QUERY = "Search text is not valid."
_NO_ROWS = "No documents match."
_NARROW = "Narrow the search to see more documents."
_ALL = "All"
_STATUS_LABELS = {_ALL: None, "Needs review": "needs_review", "Approved": "approved"}

_QUERY = "documents_query"
_SOURCE = "documents_source"
_STATUS = "documents_status"
_PAGE = "documents_page"
_SELECTED = "documents_selected"
_PENDING = "documents_pending"
_FLASH = "documents_flash"
_DEFAULTS: dict[str, Any] = {
    _QUERY: "",
    _SOURCE: None,
    _STATUS: None,
    _PAGE: 0,
    _SELECTED: None,
    _PENDING: None,
    _FLASH: None,
}


def _init_state() -> None:
    for key, value in _DEFAULTS.items():
        st.session_state.setdefault(key, value)


def _read_failed(exc: Exception) -> None:
    _log.error("documents list failed: %s", type(exc).__name__)
    st.error(_UNREADABLE)
    st.stop()


def _store_or_stop() -> Any:
    try:
        return get_store()
    except Exception as exc:
        _read_failed(exc)
        raise  # unreachable: st.stop() raises


def _load_sources(store: Any) -> list[str]:
    try:
        return list(store.list_document_sources())
    except Exception as exc:
        _read_failed(exc)
        raise  # unreachable: st.stop() raises


def _reset_selection() -> None:
    st.session_state[_SELECTED] = None
    st.session_state[_PENDING] = None


def _status_label() -> str:
    for label, value in _STATUS_LABELS.items():
        if value == st.session_state[_STATUS]:
            return label
    return _ALL


def _filter_form(sources: list[str]) -> None:
    source_options = [_ALL, *sources]
    current = st.session_state[_SOURCE]
    source_index = source_options.index(current) if current in sources else 0
    status_options = list(_STATUS_LABELS)
    with st.form("documents_form"):
        query: Any = st.text_input("Search", value=st.session_state[_QUERY], max_chars=200)
        source: Any = st.selectbox("Source", source_options, index=source_index)
        status: Any = st.selectbox(
            "Status", status_options, index=status_options.index(_status_label())
        )
        applied = st.form_submit_button("Apply")
    if applied:
        st.session_state[_QUERY] = str(query).strip()
        st.session_state[_SOURCE] = None if source == _ALL else str(source)
        st.session_state[_STATUS] = _STATUS_LABELS[str(status)]
        st.session_state[_PAGE] = 0
        _reset_selection()


def _effective_source(sources: list[str]) -> str | None:
    source = st.session_state[_SOURCE]
    return source if source in sources else None


def _last_page(total: int) -> int:
    return min(max(total - 1, 0) // _PAGE_SIZE, MAX_OFFSET // _PAGE_SIZE)


def _fetch(store: Any, sources: list[str]) -> DocumentPage:
    try:
        return store.list_documents(
            query=st.session_state[_QUERY],
            source=_effective_source(sources),
            status=st.session_state[_STATUS],
            offset=st.session_state[_PAGE] * _PAGE_SIZE,
            limit=_PAGE_SIZE,
        )
    except ValueError as exc:
        _log.error("documents list failed: %s", type(exc).__name__)
        st.error(_BAD_QUERY)
        st.stop()
        raise  # unreachable: st.stop() raises
    except Exception as exc:
        _read_failed(exc)
        raise  # unreachable: st.stop() raises


def _clamp_page(total: int) -> None:
    last = _last_page(total)
    if st.session_state[_PAGE] > last:
        st.session_state[_PAGE] = last
        st.rerun()


def _row(doc: DocumentSummary) -> dict[str, str]:
    return {
        "Title": doc.title,
        "Source": doc.source,
        "Status": doc.status,
        "Updated": doc.last_updated.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC"),
        "Scope": "Shared" if doc.shared else "Tenant",
    }


def _show_table(rows: tuple[DocumentSummary, ...]) -> None:
    if not rows:
        st.text(_NO_ROWS)
        return
    st.dataframe([_row(doc) for doc in rows], hide_index=True)


def _show_paging(total: int) -> None:
    page = st.session_state[_PAGE]
    next_offset = (page + 1) * _PAGE_SIZE
    previous = st.button("Previous", key="documents_prev", disabled=page == 0)
    following = st.button(
        "Next", key="documents_next", disabled=next_offset >= total or next_offset > MAX_OFFSET
    )
    if previous or following:
        st.session_state[_PAGE] = page + (1 if following else -1)
        _reset_selection()
        st.rerun()


def _show_list(result: DocumentPage) -> None:
    last = _last_page(result.total)
    st.text(f"Page {st.session_state[_PAGE] + 1} of {last + 1}. {result.total} documents.")
    _show_table(result.rows)
    _show_paging(result.total)
    if result.total > MAX_OFFSET + _PAGE_SIZE:
        st.text(_NARROW)


# --- detail and review (T8) region below the list helpers ---------------------------


def _detail_and_review(rows: tuple[DocumentSummary, ...], user: dict[str, Any]) -> None:
    """Placeholder: T8 adds the document pick, the detail and the review here."""


def _page() -> None:
    user = get_current_user()
    if user is None:
        st.stop()
        return
    if not get_current_tenant():
        render_no_access()
        st.stop()
    _init_state()
    st.title(_TITLE)
    st.caption(_CAPTION)
    flash = st.session_state.pop(_FLASH, None)
    if flash:
        st.success(flash)
    store = _store_or_stop()
    sources = _load_sources(store)
    _filter_form(sources)
    result = _fetch(store, sources)
    _clamp_page(result.total)
    _show_list(result)
    # --- detail and review (T8) ---
    _detail_and_review(result.rows, user)


_page()

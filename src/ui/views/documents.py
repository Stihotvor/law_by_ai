"""Documents page: search, filters, paging, table, document detail and admin review.

The script body does the work after ``app.py`` signed the user in (never a widget
callback). Titles and sources can hold markup, so the table shows them as data. Every
failure shows one fixed text. The log holds class names only, never the search text.
The page never passes a tenant id: the store reads it from the session context.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import UTC, date, datetime
from typing import Any

import streamlit as st
from redis.exceptions import RedisError

from agents.document_processor import OVERLAP_CHARS
from config.settings import get_settings
from core.content_hash import text_digest
from core.document_links import LinkQueue, RelatedLaw
from core.documents import (
    MAX_OFFSET,
    DocumentPage,
    DocumentSummary,
    updated_range,
)
from core.law_names import short_name
from core.security import PrincipalRequiredError
from core.security.actor_throttle import ActorThrottle
from core.security.rbac import is_admin
from core.security.tenant import get_current_tenant
from data.models import DocumentStatus
from plugins.relational_db.postgres import (
    StoreDocumentNotFoundError,
    StoreDocumentTextChangedError,
    StoreQueryTimedOutError,
)
from ui.components import updated_dates
from ui.components.area_labels import AREA_LABELS
from ui.components.auth import admin_only, get_current_user, get_redis, get_store
from ui.components.citations import show_official, show_source
from ui.components.filters import filters_button, show_active_filters
from ui.components.law_source import ACTS, READ_TAB
from ui.components.no_access import render_no_access
from ui.search_service import find_similar_documents

_log = logging.getLogger(__name__)

_PAGE_SIZE = 20
_TITLE = "Documents"
_UNREADABLE = "Documents cannot be read now."
_BAD_QUERY = "Search text is not valid."
_NO_ROWS = "No documents match."
_NARROW = "Narrow the search to see more documents."
_ALL = "All"
_STATUS_LABELS = {_ALL: None, "Needs review": "needs_review", "Approved": "approved"}
_THROTTLE_PREFIX = "documents:search:"
_THROTTLED_MSG = "Too many searches in a short time. Try again later."
_SEARCH_UNAVAILABLE = "Search unavailable. Try again later."

_QUERY = "documents_query"
_SOURCE = "documents_source"
_STATUS = "documents_status"
_AREA_FILTER = "documents_area_filter"
_FROM = "documents_updated_from"
_TO = "documents_updated_to"
_PAGE = "documents_page"
_SELECTED = "documents_selected"
_PENDING = "documents_pending"
_FLASH = "documents_flash"
# (id, marker) of the text that the page showed last.
_SHOWN = "documents_shown"
# Id of the document whose text changed while the admin had it open.
_CHANGED = "documents_changed"
_PICK = "documents_pick"
# Number in the key of the Filters popover: a new key draws it closed, over the results.
_FILTERS_DRAWN = "documents_filters_drawn"
# Query parameter with the id of one document to show, as "Local version" of Search sets it.
_OPEN = "document"
# (id, quote) of the search result that was opened, as "Local version" of Search sets it.
_FOUND = "documents_found"
# The first line of an article. A reference inside a sentence is written "art.".
_ARTICLE = re.compile(r"^[ \t]*Art\.[ \t\xa0]*\d", re.MULTILINE)
_AREA = "documents_area"
_USER = "documents_user"
_SIMILAR = "documents_similar"
# Fixed keys: without one, a new default value makes a new widget, and the browser drops the
# value that the user enters next.
_QUERY_BOX = "documents_query_box"
_SOURCE_BOX = "documents_source_box"
_STATUS_BOX = "documents_status_box"
_AREA_FILTER_BOX = "documents_area_filter_box"
_FROM_BOX = "documents_updated_from_box"
_TO_BOX = "documents_updated_to_box"
_BOXES = (_QUERY_BOX, _SOURCE_BOX, _STATUS_BOX, _AREA_FILTER_BOX, _FROM_BOX, _TO_BOX)
_KEYS = (
    _QUERY,
    _SOURCE,
    _STATUS,
    _AREA_FILTER,
    _FROM,
    _TO,
    _PAGE,
    _SELECTED,
    _PENDING,
    _FLASH,
    _SHOWN,
    _CHANGED,
    _PICK,
    _AREA,
    _SIMILAR,
    *_BOXES,
)
_DEFAULTS: dict[str, Any] = {
    _QUERY: "",
    _SOURCE: None,
    _STATUS: None,
    _AREA_FILTER: None,
    _FROM: None,
    _TO: None,
    _PAGE: 0,
    _SELECTED: None,
    _PENDING: None,
    _FLASH: None,
    _SHOWN: None,
    _CHANGED: None,
}


def _init_state(user: dict[str, Any]) -> None:
    if st.session_state.get(_USER) != user["id"]:
        for key in _KEYS:
            st.session_state.pop(key, None)
        st.session_state[_USER] = user["id"]
    for key, value in _DEFAULTS.items():
        st.session_state.setdefault(key, value)


def _read_failed(exc: Exception) -> None:
    if isinstance(exc, StoreQueryTimedOutError):
        _log.error("documents list timed out: %s", type(exc).__name__)
    else:
        _log.error("documents list failed: %s", type(exc).__name__)
    st.error(_UNREADABLE)
    st.stop()


def _store_or_stop() -> Any:
    try:
        return get_store()
    except Exception as exc:
        _read_failed(exc)
        raise  # unreachable: st.stop() raises


def _search_limiter() -> ActorThrottle:
    s = get_settings()
    return ActorThrottle(
        get_redis(),
        s.documents_search_throttle_max_hits,
        s.documents_search_throttle_window_s,
        _THROTTLE_PREFIX,
    )


def _throttled() -> None:
    """Reject the request: logged and shown distinctly from a store failure (QA T1)."""
    _log.warning("documents list throttled")
    st.error(_THROTTLED_MSG)
    st.stop()


def _check_throttle(actor_id: str) -> None:
    """Gate every rerun of ``_page()`` before ``_load_sources``/``_fetch`` run.

    A Redis outage or a malformed throttle setting (``ValueError`` from ``Settings``)
    fails closed with a fixed message, distinct from a throttle rejection: neither
    lets the request reach the store.
    """
    try:
        allowed = _search_limiter().hit(actor_id)
    except (RedisError, ValueError) as exc:
        _log.error("documents search throttle unavailable: %s", type(exc).__name__)
        st.error(_SEARCH_UNAVAILABLE)
        st.stop()
        return
    if not allowed:
        _throttled()


def _load_sources(store: Any, *, approved_only: bool) -> list[str]:
    try:
        return list(store.list_document_sources(approved_only=approved_only))
    except Exception as exc:
        _read_failed(exc)
        raise  # unreachable: st.stop() raises


def _reset_selection() -> None:
    st.session_state.pop(_PICK, None)
    for key in (_SELECTED, _PENDING, _SHOWN, _CHANGED):
        st.session_state[key] = None


def _status_label() -> str:
    for label, value in _STATUS_LABELS.items():
        if value == st.session_state[_STATUS]:
            return label
    return _ALL


def _source_label(source: str | None) -> str:
    if source is None:
        return _ALL
    return f"Source: {source}"


def _area_filter_label(area: str | None) -> str:
    return _ALL if area is None else AREA_LABELS[area]


def _day(label: str, applied: date | None, key: str) -> date | None:
    return st.date_input(
        label,
        value=applied,
        min_value=updated_dates.FIRST_DAY,
        max_value=updated_dates.LAST_DAY,
        format="YYYY-MM-DD",
        key=key,
    )


def _close_filters() -> None:
    """After a submit, show the results. Wrong dates keep the popover open at their error."""
    try:
        updated_range(st.session_state.get(_FROM_BOX), st.session_state.get(_TO_BOX))
    except ValueError:
        return
    st.session_state[_FILTERS_DRAWN] = st.session_state.get(_FILTERS_DRAWN, 0) + 1


def _filter_form(sources: list[str], *, admin: bool) -> None:
    source_options: list[str | None] = [None, *sources]
    if st.session_state[_SOURCE] not in sources:
        # The box goes back to All, so the filter must not return with the source.
        st.session_state[_SOURCE] = None
    source_index = source_options.index(st.session_state[_SOURCE])
    status_options = list(_STATUS_LABELS)
    with st.form("documents_form"):
        query: Any = st.text_input(
            "Search", value=st.session_state[_QUERY], max_chars=200, key=_QUERY_BOX
        )
        with filters_button(f"documents_filters_{st.session_state.get(_FILTERS_DRAWN, 0)}"):
            source: Any = st.selectbox(
                "Source",
                source_options,
                index=source_index,
                format_func=_source_label,
                key=_SOURCE_BOX,
            )
            status: Any = _ALL  # a reader sees approved documents only, so there is no choice
            if admin:
                status = st.selectbox(
                    "Status",
                    status_options,
                    index=status_options.index(_status_label()),
                    key=_STATUS_BOX,
                )
            area_options: list[str | None] = [None, *AREA_LABELS]
            area: Any = st.selectbox(
                "Area of law",
                area_options,
                index=area_options.index(st.session_state[_AREA_FILTER]),
                format_func=_area_filter_label,
                key=_AREA_FILTER_BOX,
            )
            first = _day(updated_dates.FROM_LABEL, st.session_state[_FROM], _FROM_BOX)
            last = _day(updated_dates.TO_LABEL, st.session_state[_TO], _TO_BOX)
            dates_error = st.empty()
            st.caption(updated_dates.CAPTION)
            # The first submit button: Enter in the search box presses it.
            applied = st.form_submit_button("Apply filters", on_click=_close_filters)
        searched = st.form_submit_button("Search", on_click=_close_filters)
        # The dates can sit in a closed popover, so the reason also shows here.
        not_searched = st.empty()
    if applied or searched:
        try:
            updated_range(first, last)
        except ValueError:
            dates_error.error(updated_dates.BAD_ORDER)
            not_searched.error(updated_dates.BAD_ORDER)
            return
        st.session_state[_FROM] = first
        st.session_state[_TO] = last
        st.session_state[_QUERY] = str(query).strip()
        st.session_state[_SOURCE] = None if source is None else str(source)
        st.session_state[_STATUS] = _STATUS_LABELS[str(status)]
        st.session_state[_AREA_FILTER] = None if area is None else str(area)
        st.session_state[_PAGE] = 0
        _reset_selection()


def _active_filters(*, admin: bool) -> list[str]:
    active: list[str] = []
    if (source := st.session_state[_SOURCE]) is not None:
        active.append(_source_label(source))
    if admin and st.session_state[_STATUS] is not None:
        active.append(f"Status: {_status_label()}")
    if (area := st.session_state[_AREA_FILTER]) is not None:
        active.append(f"Area of law: {AREA_LABELS[area]}")
    if (first := st.session_state[_FROM]) is not None:
        active.append(f"{updated_dates.FROM_LABEL} {first.isoformat()}")
    if (last := st.session_state[_TO]) is not None:
        active.append(f"{updated_dates.TO_LABEL} {last.isoformat()}")
    return active


def _clear_filters() -> None:
    """Drop every filter; the search text stays."""
    for key in (_SOURCE, _STATUS, _AREA_FILTER, _FROM, _TO):
        st.session_state[key] = None
    for key, value in (
        (_SOURCE_BOX, None),
        (_STATUS_BOX, _ALL),
        (_AREA_FILTER_BOX, None),
        (_FROM_BOX, None),
        (_TO_BOX, None),
    ):
        st.session_state[key] = value
    st.session_state[_PAGE] = 0
    _reset_selection()


def _effective_source(sources: list[str]) -> str | None:
    source = st.session_state[_SOURCE]
    return source if source in sources else None


def _last_page(total: int) -> int:
    return min(max(total - 1, 0) // _PAGE_SIZE, MAX_OFFSET // _PAGE_SIZE)


def _fetch(store: Any, sources: list[str], *, admin: bool) -> DocumentPage:
    updated_from, updated_before = updated_range(st.session_state[_FROM], st.session_state[_TO])
    try:
        return store.list_documents(
            query=st.session_state[_QUERY],
            source=_effective_source(sources),
            status=st.session_state[_STATUS] if admin else DocumentStatus.APPROVED.value,
            area=st.session_state[_AREA_FILTER],
            updated_from=updated_from,
            updated_before=updated_before,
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


# --- detail and review ---------------------------------------------------------------


_NOT_FOUND = "Document not found."
_EXPIRED = "Session expired. Sign in again."
_REVIEW_FAILED = "The review action failed. Try again later."
_TEXT_CHANGED = "The text of this document changed. Read the new text before you approve it."
_MOVED = "This document is no longer on this page of the list. Nothing was approved."
_SHORTENED = "Text shortened. Open the source for the full text."
_MAX_TEXT = 100000
# An opened document is for reading, so it shows whole laws: the Civil Code is over 500,000
# characters. The limit only protects the browser.
_MAX_OPENED_TEXT = 2000000
_APPROVE_SHORTENED = (
    "The page shows only the first 100,000 characters. Your approval covers the full text. "
    "Read the rest at the source first."
)
_APPROVE = "approve"
_REJECT = "reject"
_QUESTIONS = {
    _APPROVE: "Approve this document?",
    _REJECT: "Reject this document? The document is deleted.",
}
# An approved document is deleted, not rejected; the store call is the same.
_DELETE_LABEL = "Delete document"
_DELETE_QUESTION = "Delete this document? Its address is not fetched again."
_DELETED = "Document deleted."
_NO_AREA = "Not set"
_RELATED_UNREADABLE = "Related laws cannot be read now."
_NOT_HERE = "not in Documents"
_NO_LINKS = "No links found."
_QUEUE_NOTES = {
    LinkQueue.WAITING: "Links are still being prepared. Open the page again in a few minutes.",
    LinkQueue.FAILED: "Links could not be prepared yet.",
}
_PUBLICATIONS = {"DU": "Journal of Laws", "MP": "Monitor Polski"}
_RELATIONS = {"CITES": "cites", "AMENDS": "amends", "REPEALS": "repeals"}
# Entries in one list of related laws: each one is a button, so this protects the browser.
_MAX_RELATED = 100
_RELATED_CUT = f"Only the first {_MAX_RELATED} laws are shown."
_SIMILAR_LABEL = "Show similar documents"
_SIMILAR_NOTE = "Nearest approved documents by meaning. They can still be unrelated."
_NO_SIMILAR = "No similar documents found."
_SIMILAR_UNREADABLE = "Similar documents cannot be read now."
_DONE = {_APPROVE: "Document approved.", _REJECT: "Document rejected."}


def _label(doc: DocumentSummary) -> str:
    return f"{doc.title} | {doc.source} | {_stamp(doc.last_updated)}"


def _stamp(when: datetime) -> str:
    return "Updated " + when.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC")


def _open_approval(doc_id: object) -> bool:
    """Whether an approval of *doc_id* is not finished: open, or stopped by a new text."""
    pending = st.session_state[_PENDING]
    if isinstance(pending, dict) and pending.get("action") == _APPROVE:
        return pending.get("id") == doc_id
    return st.session_state[_CHANGED] == doc_id


def _pick(rows: tuple[DocumentSummary, ...]) -> str | None:
    ids = [doc.id for doc in rows]
    labels = {doc.id: _label(doc) for doc in rows}
    selected = st.session_state[_SELECTED]
    if selected is not None and selected not in ids:
        if _open_approval(selected):
            st.warning(_MOVED)  # a new text can move the document in the list
        selected = None
        _reset_selection()
    picked = st.selectbox(
        "Document",
        ids,
        index=ids.index(selected) if selected is not None else None,
        format_func=lambda doc_id: labels.get(doc_id, ""),
        key=_PICK,
    )
    st.session_state[_SELECTED] = picked
    return str(picked) if picked is not None else None


def _read_document(store: Any, doc_id: str, *, admin: bool) -> dict[str, Any] | None:
    """``None`` also for a reader who is not an admin and a document that waits for review."""
    try:
        doc = store.get_document(doc_id)
    except Exception as exc:
        _read_failed(exc)
        raise  # unreachable: st.stop() raises
    if doc is None or (not admin and doc["status"] != DocumentStatus.APPROVED.value):
        return None
    return dict(doc)


def _updated_text(value: Any) -> str:
    try:
        return _stamp(datetime.fromisoformat(str(value)))
    except ValueError:
        return "Updated " + str(value)


def _area_label(area: str | None) -> str:
    return _NO_AREA if area is None else AREA_LABELS.get(area, area)


def _article_start(text: str, doc_id: str) -> int:
    """Where to start the opened text: the article that holds the found quote, else 0."""
    found = st.session_state.get(_FOUND)
    if found is None or found[0] != doc_id:
        return 0
    at = text.find(found[1])
    if at < 0:
        return 0
    start = text.rfind("\n", 0, at) + 1
    # A chunk opens with the last characters of the one before it, often the end of the
    # previous article. A heading that close after the start is the article of the quote.
    last = at + min(OVERLAP_CHARS, len(found[1]) - 1)
    for heading in _ARTICLE.finditer(text):
        if heading.start() > last:
            break
        start = heading.start()
    return start


def _show_detail(doc: dict[str, Any], *, opened: bool = False) -> None:
    st.text(str(doc["title"]))
    st.text(f"Source: {doc['source']}")
    st.text(f"Status: {doc['status']}")
    if (doc["metadata"] or {}).get("origin") == "scan":
        st.text("Text origin: Scan (read by OCR)")  # needs a closer look
    if doc.get("doc_type"):
        st.text(f"Document type: {doc['doc_type']}")
    if doc.get("area"):
        st.text(f"Area of law: {_area_label(doc['area'])}")
    st.text(_updated_text(doc["last_updated"]))
    if opened:
        official, pdf, _ = st.columns(3)
        show_official(str(doc["source_url"]), official, pdf)
    else:
        show_source(str(doc["source_url"]))
    if doc["metadata"] and not opened:
        meta = json.dumps(
            doc["metadata"], indent=2, sort_keys=True, ensure_ascii=False, default=str
        )
        st.code(meta, language="json")
    text = str(doc["content"])
    limit = _MAX_OPENED_TEXT if opened else _MAX_TEXT
    start = _article_start(text, str(doc["id"])) if opened else 0
    if start and st.toggle("Show from the start of the document", key="documents_from_start"):
        start = 0
    with st.container(height=400):
        st.text(text[start : start + limit])
    if len(text) - start > limit:
        st.text(_SHORTENED)


def _law_name(law: RelatedLaw) -> str:
    """The short name, the title, or where the act is published when neither is known."""
    name = short_name(law.law_key, law.title or "")
    if name != law.law_key:
        return name
    publisher, year, number = law.law_key.split("/")
    publication = _PUBLICATIONS.get(publisher)
    return f"{publication} {year}, item {number}" if publication else law.law_key


def _outside_law(direction: str, law: RelatedLaw, how: str) -> None:
    """A law that is not in Documents: its name and where its text can be read."""
    st.text(f"{_law_name(law)} ({how}), {_NOT_HERE}")
    official, pdf, _ = st.columns(3)
    if law.text_html:
        official.link_button("Official source", f"{ACTS}{law.law_key}/text.html")
    if law.text_pdf:
        pdf.link_button("PDF", f"{ACTS}{law.law_key}/text.pdf")
    key = f"documents_dated_{direction}_{law.law_key}"
    if law.dated and st.button(f"Read in Law on a date: {short_name(law.law_key)}", key=key):
        # The widgets of that page take their values from the session.
        st.session_state["law_read_law"] = law.law_key
        st.session_state["law_tabs"] = READ_TAB
        st.switch_page("views/law.py")


def _related_list(
    heading: str, direction: str, laws: tuple[RelatedLaw, ...], queue: LinkQueue | None
) -> None:
    st.subheader(heading)
    if not laws:
        st.text(_NO_LINKS if queue is None else _QUEUE_NOTES[queue])
    for law in laws[:_MAX_RELATED]:
        how = ", ".join(_RELATIONS.get(kind, kind) for kind in law.relationships)
        if law.document_id is None:
            _outside_law(direction, law, how)
            continue
        st.text(f"{_law_name(law)} ({how})")
        # A law can be in both lists, so the key holds the list too.
        if st.button(f"Open {law.law_key}", key=f"documents_{direction}_{law.law_key}"):
            st.query_params[_OPEN] = law.document_id
            st.session_state.pop(_FOUND, None)
            st.rerun()
    if len(laws) > _MAX_RELATED:
        st.text(_RELATED_CUT)


def _show_related(store: Any, doc_id: str) -> None:
    """The laws that this law refers to and that refer to it. A failure keeps the page."""
    try:
        related = store.law_link_reader().related(doc_id)
    except Exception as exc:
        _log.error("documents related laws failed: %s", type(exc).__name__)
        st.text(_RELATED_UNREADABLE)
        return
    if related is None:
        return
    _related_list("This law refers to", "out", related.outgoing, related.outgoing_queue)
    _related_list("Laws that refer to this law", "in", related.incoming, related.incoming_queue)


def _show_similar(doc_id: str) -> None:
    """The nearest approved documents, on request. A failure keeps the page."""
    if not st.toggle(_SIMILAR_LABEL, key=_SIMILAR):
        return
    try:
        found = find_similar_documents(doc_id)
    except Exception as exc:
        _log.error("documents similar failed: %s", type(exc).__name__)
        st.text(_SIMILAR_UNREADABLE)
        return
    if not found:
        st.text(_NO_SIMILAR)
        return
    st.caption(_SIMILAR_NOTE)
    for number, other in enumerate(found, start=1):
        st.text(f"{number}. {other.title} ({other.source})")
        # By document, not by place: the list is read again on the click and can differ.
        key = f"documents_similar_{doc_id}_{other.document_id}"
        if st.button(f"Open similar document {number}", key=key):
            st.query_params[_OPEN] = other.document_id
            st.session_state.pop(_FOUND, None)
            st.rerun()


def _text_changed(doc_id: str, marker: str) -> None:
    """Drop an approval of an older text, and remember that the text changed."""
    shown = st.session_state[_SHOWN]
    changed = shown is not None and shown[0] == doc_id and shown[1] != marker
    pending = st.session_state[_PENDING]
    if (
        isinstance(pending, dict)
        and (pending.get("action"), pending.get("id")) == (_APPROVE, doc_id)
        and pending.get("hash") != marker
    ):
        st.session_state[_PENDING] = None
        changed = True
    if changed:
        st.session_state[_CHANGED] = doc_id
    elif st.session_state[_CHANGED] != doc_id:
        st.session_state[_CHANGED] = None


def _start(action: str, doc_id: str, marker: str) -> None:
    st.session_state.pop(_AREA, None)
    st.session_state[_PENDING] = {"action": action, "id": doc_id, "hash": marker}
    st.rerun()


def _review_buttons(doc: dict[str, Any], marker: str, *, was_shown: bool) -> None:
    doc_id = str(doc["id"])
    if doc["status"] == "needs_review":
        clicked = st.button("Approve", key="documents_approve", type="primary")
        if clicked and was_shown:  # else the click was on an older text
            _start(_APPROVE, doc_id, marker)
    label = _DELETE_LABEL if doc["status"] == DocumentStatus.APPROVED.value else "Reject"
    if st.button(label, key="documents_reject", type="tertiary"):
        _start(_REJECT, doc_id, marker)


@admin_only
def _write(store: Any, pending: dict[str, Any], area: str | None) -> bool:
    doc_id = str(pending["id"])
    try:
        if pending["action"] == _APPROVE:
            store.approve(doc_id, area, expected_hash=str(pending["hash"]))
        else:
            store.reject(doc_id)
    except PrincipalRequiredError as exc:
        _log.error("documents review failed: %s", type(exc).__name__)
        st.error(_EXPIRED)
        st.stop()
    except StoreDocumentNotFoundError as exc:
        _log.error("documents review failed: %s", type(exc).__name__)
        st.error(_NOT_FOUND)
        return False
    except StoreDocumentTextChangedError as exc:
        _log.warning("documents review stopped: %s", type(exc).__name__)
        st.session_state[_PENDING] = None
        st.session_state[_CHANGED] = doc_id
        st.rerun()
    except Exception as exc:
        _log.error("documents review failed: %s", type(exc).__name__)
        st.error(_REVIEW_FAILED)
        return False
    return True


def _confirm(store: Any, user: dict[str, Any], pending: dict[str, Any], area: str | None) -> None:
    if not is_admin(user["role"]):
        return
    # Checks that the row exists. The marker stays the one of the text on the page.
    doc = _read_document(store, str(pending["id"]), admin=True)
    if doc is None:
        st.error(_NOT_FOUND)
        _reset_selection()
        return
    if not _write(store, pending, area):
        return
    action = str(pending["action"])
    deleted = action == _REJECT and doc["status"] == DocumentStatus.APPROVED.value
    st.session_state[_FLASH] = _DELETED if deleted else _DONE[action]
    st.session_state[_PENDING] = None
    st.session_state[_CHANGED] = None
    if action == _REJECT:
        _reset_selection()
    st.rerun()


def _confirmation(
    store: Any, user: dict[str, Any], pending: dict[str, Any], doc: dict[str, Any]
) -> None:
    action = str(pending["action"])
    approved = doc["status"] == DocumentStatus.APPROVED.value
    st.text(_DELETE_QUESTION if action == _REJECT and approved else _QUESTIONS[action])
    shortened = len(str(doc["content"])) > _MAX_TEXT
    area = None
    if action == _APPROVE:
        if shortened:
            st.warning(_APPROVE_SHORTENED)
        area = st.selectbox("Area of law", [None, *AREA_LABELS], format_func=_area_label, key=_AREA)
    if st.button("Confirm", key="documents_confirm"):
        _confirm(store, user, pending, area)
    elif st.button("Cancel", key="documents_cancel"):
        st.session_state[_PENDING] = None
        st.rerun()


def _review(
    store: Any, user: dict[str, Any], doc: dict[str, Any], marker: str, *, was_shown: bool
) -> None:
    pending = st.session_state[_PENDING]
    valid = isinstance(pending, dict) and pending.get("action") in _QUESTIONS
    if valid and pending["id"] == doc["id"]:
        _confirmation(store, user, pending, doc)
    else:
        _review_buttons(doc, marker, was_shown=was_shown)


def _detail_and_review(store: Any, rows: tuple[DocumentSummary, ...], user: dict[str, Any]) -> None:
    doc_id = _pick(rows)
    if doc_id is None:
        return
    admin = is_admin(user["role"])
    doc = _read_document(store, doc_id, admin=admin)
    if doc is None:
        st.error(_NOT_FOUND)
        return
    if not admin:
        _show_detail(doc)
        _show_related(store, doc_id)
        _show_similar(doc_id)
        return
    shown = (doc_id, text_digest(str(doc["content"])))
    was_shown = st.session_state[_SHOWN] == shown
    _text_changed(*shown)
    if st.session_state[_CHANGED] == doc_id:
        st.warning(_TEXT_CHANGED)
    _show_detail(doc)
    # After the text: a run that a click stops earlier did not show it.
    st.session_state[_SHOWN] = shown
    _review(store, user, doc, shown[1], was_shown=was_shown)
    _show_related(store, doc_id)
    _show_similar(doc_id)


def _show_opened(store: Any, doc_id: str, *, admin: bool) -> None:
    """Show one document read-only, with a way back to the list."""
    if st.button("Show all documents", key="documents_all", type="tertiary"):
        st.query_params.clear()
        st.session_state.pop(_FOUND, None)
        st.rerun()
    doc = _read_document(store, doc_id, admin=admin)
    if doc is None:
        st.error(_NOT_FOUND)
        return
    _show_detail(doc, opened=True)
    _show_related(store, doc_id)
    _show_similar(doc_id)


def _page() -> None:
    user = get_current_user()
    if user is None:
        st.stop()
        return
    if not get_current_tenant():
        render_no_access()
        st.stop()
    _init_state(user)
    st.title(_TITLE)
    flash = st.session_state.pop(_FLASH, None)
    if flash:
        st.success(flash)
    store = _store_or_stop()
    _check_throttle(str(user["id"]))
    admin = is_admin(user["role"])
    opened = st.query_params.get(_OPEN)
    if opened:
        _show_opened(store, str(opened), admin=admin)
        return
    sources = _load_sources(store, approved_only=not admin)
    _filter_form(sources, admin=admin)
    show_active_filters(_active_filters(admin=admin), _clear_filters, key="documents_clear")
    result = _fetch(store, sources, admin=admin)
    _clamp_page(result.total)
    _show_list(result)
    _detail_and_review(store, result.rows, user)


_page()

"""To approve (admin): procedure drafts, waiting documents and marked law wordings in one list.

Drafts and documents are approved here; a law wording can only be read. The script body
does the work after ``app.py`` signed the user in (never a widget callback). Stored text
can hold markup, so it is shown with ``st.text``. A failed read of one kind keeps the
others. The page passes no tenant id: the store reads it from the session context. The
log holds class names only.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import timedelta
from typing import Any
from urllib.parse import urlencode

import streamlit as st
from sqlalchemy.exc import SQLAlchemyError

from core.documents import MAX_OFFSET
from core.law_names import short_name
from core.law_versions.build import StartBasis
from core.law_versions.search import InForce
from core.procedures import (
    PendingDraft,
    ProcedureNotFoundError,
    ProcedureService,
    ProcedureStoreError,
    title_in,
)
from core.security import PrincipalRequiredError
from core.security.tenant import get_current_tenant
from data.models import DocumentStatus
from ui.components.auth import get_current_user, get_store, require_admin
from ui.components.document_review import (
    GONE,
    LIST_KEYS,
    OPEN_KEY,
    STATE_KEYS,
    USER_KEY,
    open_in_to_approve,
    review_document,
)
from ui.components.law_source import ACTS, FIRST_DAY, LINK_PARAMS, official, set_by
from ui.components.procedure_review import review_draft, show_history

_log = logging.getLogger(__name__)

_PAGE_SIZE = 20
_DRAFTS_ERROR = "Could not load the drafts."
_DOCUMENTS_ERROR = "Documents cannot be read now."
_LAWS_ERROR = "The law texts cannot be read now. Try again later."
_SIGN_IN = "Session expired. Sign in again."
_EMPTY = "Nothing waits for approval."
_NO_WORDINGS = "No stored wording is marked for review."
_ABOUT = (
    "These wordings are not certain, and their dates can be wrong. A change that could not "
    "be tied to an article is not listed, so this list is not all that can be uncertain."
)
_NOT_RECORDED = "Not recorded until the next update"
_KINDS = {
    "all": "All",
    "procedures": "Procedures",
    "documents": "Documents",
    "wordings": "Law wordings",
}
# The cap of list_drafts: a list of this length can be longer.
_DRAFT_CAP = 100
_STORE_ERRORS = (ProcedureStoreError, ValueError, SQLAlchemyError)

# The chosen kind and page, kept apart from the widgets: the item view draws none of them.
_KIND, _KIND_BOX, _PAGE, _FLASH = LIST_KEYS


@dataclass(frozen=True)
class _Row:
    item: tuple[Any, ...]  # what OPEN_KEY holds
    name: str
    fact: str


def _init_state(user_id: str) -> None:
    # Unset on the first visit, which can come with an item opened from Documents.
    if st.session_state.get(USER_KEY) not in (None, user_id):
        for key in (*STATE_KEYS, *LIST_KEYS):
            st.session_state.pop(key, None)
    st.session_state[USER_KEY] = user_id
    st.session_state.setdefault(_KIND, "all")
    st.session_state.setdefault(_PAGE, 0)


def _service() -> ProcedureService:
    """Build the service on each rerun: ``close()`` resets the engine, so never cache it."""
    return ProcedureService(get_store().procedure_repository())


def _session_lost() -> None:
    st.error(_SIGN_IN)
    st.stop()


def _drafts() -> list[PendingDraft] | None:
    try:
        return _service().list_drafts()
    except PrincipalRequiredError:
        _session_lost()
        raise  # unreachable: st.stop() raises
    except Exception as exc:
        _log.error("to approve drafts unreadable: %s", type(exc).__name__)
        st.error(_DRAFTS_ERROR)
        return None


def _wordings() -> list[InForce] | None:
    try:
        return get_store().law_version_store().under_review()
    except Exception as exc:
        _log.error("to approve wordings unreadable: %s", type(exc).__name__)
        st.error(_LAWS_ERROR)
        return None


def _documents(offset: int, limit: int) -> tuple[list[_Row], int] | None:
    """Up to *limit* waiting documents from *offset*, and how many wait."""
    try:
        page = get_store().list_documents(
            status=DocumentStatus.NEEDS_REVIEW.value, offset=offset, limit=max(limit, 1)
        )
    except Exception as exc:
        _log.error("to approve documents unreadable: %s", type(exc).__name__)
        st.error(_DOCUMENTS_ERROR)
        return None
    rows = [
        _Row(
            ("document", doc.id),
            doc.title,
            f"Document, updated {doc.last_updated:%Y-%m-%d}",
        )
        for doc in page.rows[:limit]
    ]
    return rows, page.total


def _draft_row(service: ProcedureService, draft: PendingDraft) -> _Row:
    try:
        procedure = service.get_revision(draft.slug, draft.revision).procedure
        name = title_in(procedure.title, procedure.translations, "en")  # the page is in English
    except PrincipalRequiredError:
        _session_lost()
        raise  # unreachable: st.stop() raises
    except (ProcedureNotFoundError, *_STORE_ERRORS) as exc:
        _log.error("to approve draft unreadable: %s", type(exc).__name__)
        name = draft.slug
    fact = f"Procedure, revision {draft.revision}"
    return _Row(("procedure", draft.slug, draft.revision), name, fact)


def _wording_id(item: InForce) -> tuple[str, str, int, str]:
    version = item.version
    return (item.law_key, version.article, version.position, version.valid_from.isoformat())


def _wording_row(item: InForce) -> _Row:
    version = item.version
    name = f"Art. {version.article} · {short_name(item.law_key, version.law_title)}"
    fact = f"Law wording from {version.valid_from}, not certain"
    return _Row(("wording", *_wording_id(item)), name, fact)


def _choose_kind() -> None:
    st.session_state[_KIND] = st.session_state.get(_KIND_BOX) or "all"
    st.session_state[_PAGE] = 0


def _kind_filter(counts: dict[str, str]) -> None:
    st.segmented_control(
        "Show",
        list(_KINDS),
        default=st.session_state[_KIND],
        format_func=lambda k: f"{_KINDS[k]} ({counts[k]})" if k in counts else _KINDS[k],
        key=_KIND_BOX,
        on_change=_choose_kind,
        label_visibility="collapsed",
    )


def _show_rows(rows: list[_Row]) -> None:
    for row in rows:
        with st.container(border=True):
            text, button = st.columns([4, 1], vertical_alignment="center")
            text.text(f"{row.name}\n{row.fact}")
            key = "to_approve_open " + " ".join(str(part) for part in row.item)
            if button.button("Review", key=key):
                if row.item[0] == "document":
                    open_in_to_approve(row.item[1], st.session_state[USER_KEY])
                else:
                    st.session_state[OPEN_KEY] = row.item
                st.rerun()


def _show_list() -> None:
    kind = st.session_state[_KIND]
    # Read before the filter: its labels hold the counts.
    drafts = _drafts()
    wordings = _wordings()
    tenant = bool(get_current_tenant())
    nd = len(drafts or []) if kind in ("all", "procedures") else 0
    page = st.session_state[_PAGE]
    first = page * _PAGE_SIZE
    draft_rows = (drafts or [])[first : first + _PAGE_SIZE] if nd else []
    with_documents = kind in ("all", "documents")
    limit = _PAGE_SIZE - len(draft_rows) if with_documents else 0
    offset = max(first - nd, 0)
    if offset >= MAX_OFFSET:
        offset, limit = 0, 0
    limit = min(limit, MAX_OFFSET - offset)  # the count below stops there too
    documents = _documents(offset, limit) if tenant else None

    counts: dict[str, str] = {}
    if drafts is not None:
        counts["procedures"] = f"{len(drafts)}+" if len(drafts) >= _DRAFT_CAP else str(len(drafts))
    if documents is not None:
        counts["documents"] = str(documents[1])
    if wordings is not None:
        counts["wordings"] = str(len(wordings))
    total = sum(int(c.rstrip("+")) for c in counts.values())
    more = "+" if any(c.endswith("+") for c in counts.values()) else ""
    counts["all"] = f"{total}{more}"
    _kind_filter(counts)

    # Documents past MAX_OFFSET cannot be asked for; the wordings after them can.
    nd_docs = min(documents[1], MAX_OFFSET) if documents and with_documents else 0
    shown_wordings = (wordings or []) if kind in ("all", "wordings") else []
    listed = nd + nd_docs + len(shown_wordings)
    last = max(listed - 1, 0) // _PAGE_SIZE
    if page > last:
        st.session_state[_PAGE] = last
        st.rerun()

    # Also for an empty list: it does not mean that every wording is certain.
    if kind == "wordings" and wordings is not None:
        st.text(_ABOUT)
    rows = [_draft_row(_service(), d) for d in draft_rows]
    rows += documents[0] if documents and limit else []
    start = max(first - nd - nd_docs, 0)
    rows += [_wording_row(w) for w in shown_wordings[start : start + _PAGE_SIZE - len(rows)]]
    _show_rows(rows)
    if not listed:
        _show_empty(kind, counts)
    if last:
        _show_paging(page, last)


def _show_empty(kind: str, counts: dict[str, str]) -> None:
    """Say that nothing waits, unless the read of the shown kind failed."""
    if kind == "all":
        if {"procedures", "wordings"} <= counts.keys() and (
            "documents" in counts or not get_current_tenant()
        ):
            st.text(_EMPTY)
    elif kind in counts:
        st.text(_NO_WORDINGS if kind == "wordings" else _EMPTY)


def _show_paging(page: int, last: int) -> None:
    st.text(f"Page {page + 1} of {last + 1}.")
    previous = st.button("Previous", key="to_approve_prev", disabled=page == 0)
    following = st.button("Next", key="to_approve_next", disabled=page >= last)
    if previous or following:
        st.session_state[_PAGE] = page + (1 if following else -1)
        st.rerun()


def _done(message: str) -> None:
    st.session_state[_FLASH] = message
    st.session_state.pop(OPEN_KEY, None)
    st.rerun()


def _show_draft(slug: str, revision: int) -> None:
    drafts = _drafts()
    if drafts is None:
        return
    draft = next((d for d in drafts if (d.slug, d.revision) == (slug, revision)), None)
    if draft is None:
        st.text(GONE)
        return
    service = _service()
    st.text(f"{slug}, revision {revision}, uploaded by {draft.actor}")
    review_draft(service, draft, _done)
    st.subheader("History")
    show_history(service, slug)


def _end(item: InForce) -> str:
    version = item.version
    if version.valid_to is None:
        return ""
    if item.next_start in (None, StartBasis.UNKNOWN):
        return "not known"
    # valid_to is the first day of the next wording.
    return str(version.valid_to - timedelta(days=1))


def _show_wording(wording: tuple[str, str, int, str]) -> None:
    wordings = _wordings()
    if wordings is None:
        return
    item = next((w for w in wordings if _wording_id(w) == wording), None)
    if item is None:
        st.text(GONE)
        return
    version = item.version
    act, what = official(item)
    if version.text is None:  # as on Law on a date, no source for a wording with no text
        act, what = "", "No text is stored for this wording."
    start = str(version.valid_from)
    if version.start_basis == StartBasis.UNKNOWN:
        start = f"already on {start}"
    st.text(_ABOUT)
    for label, value in (
        ("Law", short_name(item.law_key, version.law_title)),
        ("Article", version.article),
        ("Start", start),
        ("End", _end(item)),
        ("Why", version.doubt or _NOT_RECORDED),
        ("Set by", set_by(version).removeprefix("Wording set by ")),
        ("The source is", what),
    ):
        st.text(f"{label}: {value}")
    if act:
        st.link_button("Open official source", f"{ACTS}{act}/text.html", type="tertiary")
    # Law on a date refuses an earlier day.
    if version.valid_from >= FIRST_DAY:
        values = (item.law_key, version.article, version.valid_from)
        query = urlencode(dict(zip(LINK_PARAMS, values, strict=True)))
        st.link_button("Read on that day", f"law?{query}", type="tertiary")


def _show_item(item: tuple[Any, ...]) -> None:
    if st.button("Back to list", key="to_approve_back", type="tertiary"):
        st.session_state.pop(OPEN_KEY, None)
        st.rerun()
    if item[0] == "procedure":
        _show_draft(item[1], item[2])
    elif item[0] == "wording":
        _show_wording(item[1:])
    elif not get_current_tenant():
        st.text(GONE)
    else:
        try:
            store = get_store()
        except Exception as exc:
            _log.error("to approve store failed: %s", type(exc).__name__)
            st.error(_DOCUMENTS_ERROR)
            return
        review_document(store, item[1], _done)


def _page() -> None:
    require_admin()
    user = get_current_user()
    if user is None:
        st.stop()
        return
    _init_state(str(user["id"]))
    st.title("To approve")
    flash = st.session_state.pop(_FLASH, None)
    if flash:
        st.success(flash)
    item = st.session_state.get(OPEN_KEY)
    if item is None:
        _show_list()
    else:
        _show_item(item)


_page()

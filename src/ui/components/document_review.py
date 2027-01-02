"""Approve or reject one waiting document on To approve.

An approval is for the text that the page showed: a click on a text that was not shown is
lost, a new text gives a warning, and the store compares the hash once more. Approve and
Reject act only on a row that still waits, so an approved document is never rejected here.
The log holds class names only.
"""

from __future__ import annotations

import logging
from typing import Any

import streamlit as st

from core.content_hash import text_digest
from core.security import PrincipalRequiredError
from data.models import DocumentStatus
from plugins.relational_db.postgres import (
    StoreDocumentNotFoundError,
    StoreDocumentTextChangedError,
)
from ui.components.area_labels import AREA_LABELS
from ui.components.auth import admin_only
from ui.components.document_view import MAX_TEXT, area_label, show_document

__all__ = [
    "LIST_KEYS",
    "OPEN_KEY",
    "STATE_KEYS",
    "USER_KEY",
    "open_in_to_approve",
    "review_document",
]

_log = logging.getLogger(__name__)

# The item that To approve shows: a tuple that starts with its kind.
OPEN_KEY = "to_approve_open"
_PENDING = "to_approve_pending"
# (id, marker) of the text that the page showed last.
_SHOWN = "to_approve_shown"
# Id of the document whose text changed while the admin had it open.
_CHANGED = "to_approve_changed"
_AREA = "to_approve_area"
# The list filter, its widget, the page and the message of To approve.
LIST_KEYS = ("to_approve_kind", "to_approve_kind_box", "to_approve_page", "to_approve_flash")
# Whose state these keys hold: another user starts empty.
USER_KEY = "to_approve_user"
STATE_KEYS = (OPEN_KEY, _PENDING, _SHOWN, _CHANGED, _AREA)

_UNREADABLE = "Documents cannot be read now."
_EXPIRED = "Session expired. Sign in again."
_FAILED = "The review action failed. Try again later."
_NOT_FOUND = "Document not found."
GONE = "This item no longer waits for review."
_TEXT_CHANGED = "The text of this document changed. Read the new text before you approve it."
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
_DONE = {_APPROVE: "Document approved.", _REJECT: "Document rejected."}


def open_in_to_approve(doc_id: str, user_id: str) -> None:
    """Make To approve show the document *doc_id* to *user_id*, with no older action."""
    if st.session_state.get(USER_KEY) != user_id:
        for key in (_SHOWN, _CHANGED, _AREA, *LIST_KEYS):
            st.session_state.pop(key, None)
    st.session_state.pop(_PENDING, None)
    st.session_state[USER_KEY] = user_id
    st.session_state[OPEN_KEY] = ("document", doc_id)


def _read(store: Any, doc_id: str) -> dict[str, Any] | None:
    """The document if it still waits for review, else ``None``."""
    try:
        doc = store.get_document(doc_id)
    except Exception as exc:
        _log.error("to approve document unreadable: %s", type(exc).__name__)
        st.error(_UNREADABLE)
        st.stop()
        raise  # unreachable: st.stop() raises
    if doc is None or doc["status"] != DocumentStatus.NEEDS_REVIEW.value:
        return None
    return dict(doc)


def _text_changed(doc_id: str, marker: str) -> None:
    """Drop an approval of an older text, and remember that the text changed."""
    shown = st.session_state.get(_SHOWN)
    changed = shown is not None and shown[0] == doc_id and shown[1] != marker
    pending = st.session_state.get(_PENDING)
    if (
        pending is not None
        and (pending["action"], pending["id"]) == (_APPROVE, doc_id)
        and pending["hash"] != marker
    ):
        st.session_state[_PENDING] = None
        changed = True
    if changed:
        st.session_state[_CHANGED] = doc_id
    elif st.session_state.get(_CHANGED) != doc_id:
        st.session_state[_CHANGED] = None


def _start(action: str, doc_id: str, marker: str) -> None:
    st.session_state.pop(_AREA, None)
    st.session_state[_PENDING] = {"action": action, "id": doc_id, "hash": marker}
    st.rerun()


def _buttons(doc_id: str, marker: str, *, was_shown: bool) -> None:
    clicked = st.button("Approve", key="to_approve_approve", type="primary")
    if clicked and was_shown:  # else the click was on an older text
        _start(_APPROVE, doc_id, marker)
    if st.button("Reject", key="to_approve_reject", type="tertiary"):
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
        _log.error("to approve review failed: %s", type(exc).__name__)
        st.error(_EXPIRED)
        st.stop()
    except StoreDocumentNotFoundError as exc:
        _log.error("to approve review failed: %s", type(exc).__name__)
        st.error(_NOT_FOUND)
        return False
    except StoreDocumentTextChangedError as exc:
        _log.warning("to approve review stopped: %s", type(exc).__name__)
        st.session_state[_PENDING] = None
        st.session_state[_CHANGED] = doc_id
        st.rerun()
    except Exception as exc:
        _log.error("to approve review failed: %s", type(exc).__name__)
        st.error(_FAILED)
        return False
    return True


def _confirmation(store: Any, pending: dict[str, Any], doc: dict[str, Any], done: Any) -> None:
    action = str(pending["action"])
    st.text(_QUESTIONS[action])
    area = None
    if action == _APPROVE:
        if len(str(doc["content"])) > MAX_TEXT:
            st.warning(_APPROVE_SHORTENED)
        area = st.selectbox("Area of law", [None, *AREA_LABELS], format_func=area_label, key=_AREA)
    if st.button("Confirm", key="to_approve_confirm"):
        # Again, just before the write: another admin may have approved it.
        if _read(store, str(doc["id"])) is None:
            st.session_state[_PENDING] = None
            st.error(GONE)
        elif _write(store, pending, area):
            st.session_state[_PENDING] = None
            st.session_state[_CHANGED] = None
            done(_DONE[action])
    elif st.button("Cancel", key="to_approve_cancel"):
        st.session_state[_PENDING] = None
        st.rerun()


def review_document(store: Any, doc_id: str, done: Any) -> None:
    """Show the waiting document *doc_id* with its actions; *done* takes the message."""
    doc = _read(store, doc_id)
    if doc is None:
        st.session_state[_PENDING] = None
        st.text(GONE)
        return
    marker = text_digest(str(doc["content"]))
    was_shown = st.session_state.get(_SHOWN) == (doc_id, marker)
    _text_changed(doc_id, marker)
    if st.session_state[_CHANGED] == doc_id:
        st.warning(_TEXT_CHANGED)
    show_document(doc)
    # After the text: a run that a click stops earlier did not show it.
    st.session_state[_SHOWN] = (doc_id, marker)
    pending = st.session_state.get(_PENDING)
    if pending is not None and pending["id"] == doc_id:
        _confirmation(store, pending, doc, done)
    else:
        _buttons(doc_id, marker, was_shown=was_shown)

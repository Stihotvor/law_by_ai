"""History, comparison and approval of procedure revisions.

Procedures shows the history; To approve shows a draft with its history and approves it.
Revision text is stored data, so it is shown with ``st.code`` or escaped, never as markdown.
"""

from __future__ import annotations

import logging
from collections.abc import Callable

import streamlit as st
from sqlalchemy.exc import SQLAlchemyError

from core.procedures import (
    ApprovalRefusedError,
    PendingDraft,
    ProcedureNotFoundError,
    ProcedureService,
    ProcedureStoreError,
    RevisionInfo,
    revision_yaml,
)
from core.security import PrincipalRequiredError
from core.textdiff import from_unified
from ui.components.auth import admin_only
from ui.components.comparison import show_comparison

__all__ = ["review_draft", "show_history"]

_log = logging.getLogger(__name__)

_STORE_ERROR = "Procedure store error. Try again later."
_HISTORY_ERROR = "Could not load the revision history."
_DRAFT_GONE = "This draft no longer exists."
_REFUSED = "You may not approve this draft. Ask another admin."
_REVISION_ERROR = "Could not load the revision."
_SAME_REVISION = "Choose two different revisions."
_NO_DIFFERENCE = "The two revisions have the same content."
_SIGN_IN = "Session expired. Sign in again."
_STORE_ERRORS = (ProcedureStoreError, ValueError, SQLAlchemyError)


def show_history(service: ProcedureService, slug: str) -> None:
    """The revisions of *slug*, one of them on request, and a comparison of two."""
    try:
        revisions = service.list_revisions(slug)
    except PrincipalRequiredError:
        st.error(_SIGN_IN)
        st.stop()
    except _STORE_ERRORS as exc:
        _log.error("procedure history failed: %s", type(exc).__name__)
        st.error(_HISTORY_ERROR)
        return
    if not revisions:
        st.caption("No revisions to show.")
        return
    st.dataframe(
        [
            {
                "Revision": r.revision,
                "State": r.state.value,
                "Actor": r.actor,
                "Time": r.created_at,
                "Approved by": r.approved_by,
                "Approved at": r.approved_at,
            }
            for r in revisions
        ],
        hide_index=True,
    )
    _show_revision(service, slug, revisions)
    if len(revisions) > 1:
        _show_diff(service, slug, revisions)


def _choose_revision(label: str, slug: str, revisions: list[RevisionInfo]) -> int | None:
    """Select one listed revision. The key holds the slug, so another slug starts empty."""
    numbers = [r.revision for r in revisions]
    return st.selectbox(label, numbers, index=None, key=f"{label} {slug}")


def _show_yaml(text: str) -> None:
    st.code(text, language="yaml")


def _diff_of(old: int, new: int, key: str) -> Callable[[str], None]:
    """Show a diff of revisions *old* and *new* inside the text."""

    def show(text: str) -> None:
        labels = (f"Revision {old}", f"Revision {new}")
        show_comparison(from_unified(text), labels=labels, key=key)

    return show


def _show_loaded(load: Callable[[], str], show: Callable[[str], None]) -> bool:
    """Show the text from *load* with *show*, or the fixed error text.

    Return False if the load failed.
    """
    try:
        text = load()
    except PrincipalRequiredError:
        st.error(_SIGN_IN)
        st.stop()
    except (ProcedureNotFoundError, *_STORE_ERRORS) as exc:
        _log.error("procedure revision failed: %s", type(exc).__name__)
        st.error(_REVISION_ERROR)
        return False
    if text:
        show(text)
    else:
        st.caption(_NO_DIFFERENCE)
    return True


def _show_revision(service: ProcedureService, slug: str, revisions: list[RevisionInfo]) -> None:
    chosen = _choose_revision("Show revision", slug, revisions)
    if chosen is not None:
        _show_loaded(lambda: revision_yaml(service.get_revision(slug, chosen)), _show_yaml)


def _show_diff(service: ProcedureService, slug: str, revisions: list[RevisionInfo]) -> None:
    left, right = st.columns(2)
    with left:
        old = _choose_revision("Compare revision", slug, revisions)
    with right:
        new = _choose_revision("With revision", slug, revisions)
    if old is None or new is None:
        return
    if old == new:
        st.caption(_SAME_REVISION)
        return
    _show_loaded(lambda: service.diff_revisions(slug, old, new), _diff_of(old, new, f"side {slug}"))


def review_draft(
    service: ProcedureService, draft: PendingDraft, done: Callable[[str], None]
) -> None:
    """Show what the approval publishes and offer it; *done* takes the message.

    A revision never changes, so this is exact.
    """
    slug, revision, current = draft.slug, draft.revision, draft.current_revision
    shown = _show_loaded(lambda: revision_yaml(service.get_revision(slug, revision)), _show_yaml)
    if current is not None:
        st.caption(f"Changes from the current revision {current}:")
        shown &= _show_loaded(
            lambda: service.diff_revisions(slug, current, revision),
            _diff_of(current, revision, f"side draft {slug}"),
        )
    if not shown:
        return
    # The key holds all that the admin saw. If another draft took the number, or another revision
    # became current, the click is lost and the page shows the new content first.
    key = f"approve {slug} {revision} {draft.created_at.isoformat()} {current}"
    if st.button("Approve draft", key=key, type="primary"):
        _approve(service, slug, revision, done)


@admin_only
def _approve(
    service: ProcedureService, slug: str, revision: int, done: Callable[[str], None]
) -> None:
    try:
        approved = service.approve_revision(slug, revision)
    except ProcedureNotFoundError:
        st.error(_DRAFT_GONE)
        return
    except ApprovalRefusedError:
        st.error(_REFUSED)
        return
    except PrincipalRequiredError:
        st.error(_SIGN_IN)
        st.stop()
    except _STORE_ERRORS as exc:
        _log.error("procedure write failed: %s", type(exc).__name__)
        st.error(_STORE_ERROR)
        return
    done(f"{slug}: revision {approved.revision} approved")

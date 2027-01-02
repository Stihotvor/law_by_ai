"""Delete one stored item of the signed-in user on the Ask page, in two clicks.

The open question is bound to the user and the item, so it is not shown to the next user of
the browser session. The log holds the kind of the item and the result only.
"""

from __future__ import annotations

import logging
from collections.abc import Callable

import streamlit as st

_log = logging.getLogger(__name__)

# Session keys: (user id, item) that was asked to be confirmed, and the outcome for the next run.
PENDING_KEY = "delete_item_pending"
FLASH_KEY = "delete_item_flash"
DELETED = "Deleted."
FAILED = "The deletion failed. Try again later."


def _run(kind: str, delete: Callable[[], object]) -> bool:
    try:
        removed = delete()
    except Exception as exc:
        _log.error("delete failed: kind=%s %s", kind, type(exc).__name__)
        st.session_state[FLASH_KEY] = ("error", FAILED)
        return False
    _log.info("user deleted stored item: kind=%s row=%s", kind, removed)
    st.session_state[FLASH_KEY] = ("success", DELETED)
    return True


def show_delete_outcome() -> None:
    """Show the outcome of the last deletion once."""
    flash = st.session_state.pop(FLASH_KEY, None)
    if flash is not None:
        kind, text = flash
        (st.success if kind == "success" else st.error)(text)


def show_delete(
    user_id: str,
    kind: str,
    item: str,
    *,
    label: str,
    question: str,
    delete: Callable[[], object],
) -> bool:
    """Show the button or the confirmation; return ``True`` in the run that deleted the item.

    The caller then drops what the session still holds of the item and reruns.
    """
    pending = (user_id, f"{kind}/{item}")
    if st.session_state.get(PENDING_KEY) != pending:
        if st.button(label, key=f"delete/{kind}/{item}", type="tertiary"):
            st.session_state[PENDING_KEY] = pending
            st.rerun()
        return False
    st.text(question)
    confirmed = st.button("Confirm", key=f"confirm_delete/{kind}/{item}")
    cancelled = st.button("Cancel", key=f"cancel_delete/{kind}/{item}")
    if not (confirmed or cancelled):
        return False
    st.session_state.pop(PENDING_KEY, None)
    if confirmed and _run(kind, delete):
        return True
    st.rerun()
    return False

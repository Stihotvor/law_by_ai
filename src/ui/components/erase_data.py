"""Panel "Your data" on the Ask page: a user erases their own stored data in two clicks.

The panel takes the user id only to bind the open question to the user who opened it. The
page passes the erasure, which takes no id: it always acts on the signed-in user.
"""

from __future__ import annotations

import logging
from collections.abc import Callable

import streamlit as st

_log = logging.getLogger(__name__)

# Session keys: the id of the user who was asked to confirm, and the outcome for the next run.
PENDING_KEY = "erase_own_data_pending"
FLASH_KEY = "erase_own_data_flash"
QUESTION = "Erase all your questions, answers and ticked steps? You cannot undo this."
ERASED = "Your stored questions, answers and ticked steps are erased."
FAILED = "The erasure failed. Your data can still be there. Try again later."


def _run(erase: Callable[[], object]) -> bool:
    try:
        erase()
    except Exception as exc:
        _log.error("own data erasure failed: %s", type(exc).__name__)
        st.session_state[FLASH_KEY] = ("error", FAILED)
        return False
    st.session_state[FLASH_KEY] = ("success", ERASED)
    return True


def show_erase_outcome() -> None:
    """Show the outcome of the last erasure once."""
    flash = st.session_state.pop(FLASH_KEY, None)
    if flash is not None:
        kind, text = flash
        (st.success if kind == "success" else st.error)(text)


def show_erase_panel(user_id: str, erase: Callable[[], object]) -> bool:
    """Show the panel; return ``True`` in the run that erased the data.

    The caller then drops what the session still holds of the user and reruns.
    """
    st.subheader("Your data")
    if st.session_state.get(PENDING_KEY) != user_id:
        if st.button("Erase my data", key="erase_own_data", type="tertiary"):
            st.session_state[PENDING_KEY] = user_id
            st.rerun()
        return False
    st.text(QUESTION)
    confirmed = st.button("Confirm", key="confirm_erase_own_data")
    cancelled = st.button("Cancel", key="cancel_erase_own_data")
    if not (confirmed or cancelled):
        return False
    st.session_state.pop(PENDING_KEY, None)
    if confirmed and _run(erase):
        return True
    st.rerun()
    return False

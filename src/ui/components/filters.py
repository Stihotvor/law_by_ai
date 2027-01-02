"""The filter control of the list pages: a Filters button, the active filters, Clear filters.

Filter values can hold markup (a source name), so the active filters are shown with
``st.text``. Clearing changes the view state only, so it runs in a widget callback: the
widgets must get their new values before they exist in the next run.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

import streamlit as st

__all__ = ["CLEAR_LABEL", "LABEL", "filters_button", "show_active_filters"]

LABEL = "Filters"
CLEAR_LABEL = "Clear filters"


def filters_button(key: str | None = None) -> Any:
    """The button that opens the filters; put the filter widgets inside it.

    A popover stays open over a rerun. A caller that wants it closed passes a new *key*.
    """
    return st.popover(LABEL, icon=":material/filter_list:", key=key)


def show_active_filters(active: Sequence[str], clear: Callable[[], None], *, key: str) -> None:
    """Name each active filter and offer one button that drops them all."""
    if not active:
        return
    st.text("Active filters: " + " · ".join(active))
    st.button(CLEAR_LABEL, key=key, type="tertiary", on_click=clear)

"""Shared no-access view: the message and a link to Home (ADR-0013)."""

from __future__ import annotations

import streamlit as st

NO_ACCESS_MESSAGE = "You do not have access to this page."
# The entry script is the default (Home) page under st.navigation.
HOME_TARGET = "app.py"


def render_no_access() -> None:
    """Show the no-access message and a link to Home."""
    st.warning(NO_ACCESS_MESSAGE)
    st.page_link(HOME_TARGET, label="Home")

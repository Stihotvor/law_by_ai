"""Shared no-access view: the message and a link to Home (ADR-0013)."""

from __future__ import annotations

import streamlit as st

NO_ACCESS_MESSAGE = "You do not have access to this page."
# Session key where app.py keeps the Home StreamlitPage for the link below. A callable
# page cannot be linked by file path under st.navigation, only by its page object.
HOME_PAGE_KEY = "nav_home_page"
# Fallback for a script that runs without st.navigation: the entry script is Home.
HOME_TARGET = "app.py"


def render_no_access() -> None:
    """Show the no-access message and a link to Home."""
    st.warning(NO_ACCESS_MESSAGE)
    st.page_link(st.session_state.get(HOME_PAGE_KEY, HOME_TARGET), label="Home")

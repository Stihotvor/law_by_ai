"""Home: what the app is, which laws are loaded, and how many documents are approved.

Law titles come from the source texts and can hold markup, so they are shown with
``st.text``. The page passes no tenant id: the store reads it from the session context.
The log holds class names only.
"""

from __future__ import annotations

import logging

import streamlit as st

from ui.components.auth import get_store

_log = logging.getLogger(__name__)

_INTRO = "AI-powered platform for legal document ingestion, processing, retrieval, and analysis."
_NOT_COVERED = "A law that is not listed here is not covered by Law on a date."
_NO_LAWS = "No law texts with dates are stored yet."
_LAWS_DOWN = "The list of laws cannot be read now."
_COUNT_DOWN = "The documents cannot be counted now."


def _laws() -> None:
    st.subheader("Loaded laws")
    try:
        laws = get_store().law_version_store().loaded()
    except Exception as exc:
        _log.error("law list unreadable: %s", type(exc).__name__)
        st.error(_LAWS_DOWN)
        return
    if not laws:
        st.text(_NO_LAWS)
    for key, title, known_until in laws:
        name = f"{title} ({key})" if title else key
        st.text(f"{name}: amendments included up to {known_until}")
    st.text(_NOT_COVERED)


def _documents() -> None:
    st.subheader("Documents")
    try:
        total = get_store().list_documents(status="approved", limit=1).total
    except Exception as exc:
        _log.error("document count unreadable: %s", type(exc).__name__)
        st.error(_COUNT_DOWN)
        return
    st.text(f"Approved documents: {total}")


st.title("Law by AI")
st.write(_INTRO)
_laws()
_documents()

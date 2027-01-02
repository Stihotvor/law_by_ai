"""Home: what the app is, which laws are loaded, and how many documents are approved.

Law titles come from the source texts and can hold markup, so they are shown with
``st.text``. The page passes no tenant id: the store reads it from the session context.
The log holds class names only.
"""

from __future__ import annotations

import logging
from datetime import date
from itertools import batched

import streamlit as st

from core.law_names import short_name
from core.law_versions.search import wording_places
from ui.components.auth import get_store
from ui.components.law_update import render_law_update
from ui.search_service import get_law_vectors

_log = logging.getLogger(__name__)

_INTRO = "AI-powered platform for legal document ingestion, processing, retrieval, and analysis."
_NOT_COVERED = "A law that is not listed here is not covered by Law on a date."
_NO_LAWS = "No law texts with dates are stored yet."
_LAWS_DOWN = "The list of laws cannot be read now."
_COUNT_DOWN = "The documents cannot be counted now."
_READY = "ready to search"
_NOT_READY = "not fully searchable yet"
_STATE_DOWN = "Whether the laws are searchable cannot be checked now."
_LOOKUP = 500  # wordings asked for in one call of the vector store


# The check reads the whole stored build, so its answer is kept for a minute. A failure is
# kept too, so that a dead server does not delay every page load.
@st.cache_data(ttl=60, show_spinner=False)
def _search_state(law_key: str, known_until: date) -> str | None:
    """Whether every wording of the newest build has vectors; ``None`` when unknown.

    ``known_until`` is here so that a new build is checked at once.
    """
    try:
        versions = get_store().law_version_store().newest(law_key)
        places = wording_places(law_key, versions)
        vectors = get_law_vectors()
        for part in batched(places, _LOOKUP, strict=False):
            if vectors.missing({key: places[key] for key in part}):
                return _NOT_READY
    except Exception as exc:
        _log.error("law search state unreadable: %s", type(exc).__name__)
        return None
    return _READY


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
    lines = []
    for key, title, known_until in laws:
        text = f"{short_name(key, title)}: amendments included up to {known_until}"
        line = st.empty()
        line.text(text)
        lines.append((line, text, key, known_until))
    st.text(_NOT_COVERED)
    for line, text, key, known_until in lines:  # after the list, which must not wait
        state = _search_state(key, known_until)
        if state is None:
            st.text(_STATE_DOWN)
            break
        line.text(f"{text}; {state}")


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
# A new build changes the dates and the search state, so the cached state is dropped.
render_law_update(on_done=_search_state.clear)
_documents()

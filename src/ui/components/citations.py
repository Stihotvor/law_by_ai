"""Citation display shared by the Procedures, Ask and Search pages.

``quote`` and ``law`` can hold untrusted text, so they are shown with ``st.text``,
never as markdown. The component does not log.
"""

from __future__ import annotations

from urllib.parse import quote as url_quote
from urllib.parse import urlparse

import streamlit as st

from core.citations import Citation

PROCEDURE_DRAFT_NOTICE = (
    "These procedures were drafted by an AI and wait for the owner review. "
    "Verify with the office before you act."
)


def show_source(url: str) -> None:
    """Link an ``https`` URL; show any other value as plain text."""
    if urlparse(url).scheme.lower() == "https":
        st.markdown(f"[Source]({url_quote(url, safe=':/?#[]@!$&*+,;=%~-._')})")
    else:
        st.text(f"Source: {url}")


def show_citation(citation: Citation, *, score: bool = False) -> None:
    """Show the quote, the labels that are set and the source; with *score* the confidence."""
    if score:
        st.text(f"Confidence: {citation.confidence:.2f}")
    st.text(citation.quote)
    for label in (citation.law, citation.article, citation.paragraph):
        if label is not None:
            st.text(label)
    show_source(citation.source_url)

"""Citation display shared by the Procedures, Ask and Search pages.

``quote`` and ``law`` can hold untrusted text, so they are shown with ``st.text``,
never as markdown. The component does not log.
"""

from __future__ import annotations

from urllib.parse import quote as url_quote
from urllib.parse import urlparse

import streamlit as st
from streamlit.delta_generator import DeltaGenerator

from agents.fetch.errors import InvalidReferenceError
from agents.fetch.sources.sejm_eli import SejmEliSource
from core.citations import Citation
from core.source_url import UPLOAD_NOTE, is_upload_url

PROCEDURE_DRAFT_NOTICE = (
    "These procedures were drafted by an AI. A legal professional may not have checked them. "
    "Verify with the office before you act."
)


_ACTS = "https://api.sejm.gov.pl/eli/acts/"


def _link(url: str) -> str | None:
    """*url* safe to use as a link, or ``None`` when it is not ``https``."""
    if urlparse(url).scheme.lower() != "https":
        return None
    return url_quote(url, safe=":/?#[]@!$&*+,;=%~-._")


def show_source(url: str) -> None:
    """Link an ``https`` URL; show any other value as plain text."""
    link = _link(url)
    if link:
        st.markdown(f"[Source]({link})")
    elif is_upload_url(url):
        st.text(UPLOAD_NOTE)
    else:
        st.text(f"Source: {url}")


def show_official(url: str, official: DeltaGenerator, pdf: DeltaGenerator) -> None:
    """Show the button to the official source, and for a Polish act one to its PDF.

    A Sejm address of an act opens the readable text of that act. Any other ``https``
    address opens as it is; any other value shows as plain text.
    """
    if is_upload_url(url):
        official.text(UPLOAD_NOTE)
        return
    try:
        act = SejmEliSource.id_from_url(url)
    except InvalidReferenceError:
        link = _link(url)
        if link:
            official.link_button("Source", link)
        else:
            official.text(f"Source: {url}")
        return
    official.link_button("Official source", f"{_ACTS}{act}/text.html")
    pdf.link_button("PDF", f"{_ACTS}{act}/text.pdf")


def show_citation(citation: Citation, *, score: bool = False, source: bool = True) -> None:
    """Show the quote, the labels that are set and the source; with *score* the confidence.

    Without *source* the caller shows the source in its own way.
    """
    if score:
        st.text(f"Confidence: {citation.confidence:.2f}")
    st.text(citation.quote)
    for label in (citation.law, citation.article, citation.paragraph):
        if label is not None:
            st.text(label)
    if source:
        show_source(citation.source_url)

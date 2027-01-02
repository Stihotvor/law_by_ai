"""One quote of an approved document: confidence, details, Local version and the source.

Titles and sources can hold markup, so they are shown with ``st.text``.
"""

from __future__ import annotations

from datetime import UTC

import streamlit as st

from core.citations import Citation
from core.search.hybrid import FoundDocument
from ui.components.area_labels import AREA_LABELS
from ui.components.citations import show_citation, show_official


def _details(document: FoundDocument) -> str:
    details = [document.source, document.doc_type, document.jurisdiction]
    if document.area is not None:
        details.append(AREA_LABELS.get(document.area, document.area))
    details.append("Updated " + document.last_updated.astimezone(UTC).strftime("%Y-%m-%d"))
    return " | ".join(d for d in details if d)


def show_document_hit(citation: Citation, document: FoundDocument | None, key: str) -> None:
    """The quote and what can be done with it; *key* tells the buttons of two pages apart."""
    show_citation(citation, score=True, source=False)
    if document is not None:
        st.text(_details(document))
    local, official, pdf = st.columns(3)
    # The id is in the key: a click on a result that moved opens no other document.
    if document is not None and local.button("Local version", key=f"{key}:{document.document_id}"):
        # The Documents page starts at the article that holds this quote.
        st.session_state["documents_found"] = (document.document_id, citation.quote)
        st.switch_page("views/documents.py", query_params={"document": document.document_id})
    show_official(citation.source_url, official, pdf)

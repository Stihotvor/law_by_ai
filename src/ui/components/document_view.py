"""One stored document as Documents and To approve show it: its fields and its text.

Titles, sources and texts can hold markup, so they are shown as data.
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from typing import Any

import streamlit as st

from agents.document_processor import OVERLAP_CHARS
from ui.components.area_labels import AREA_LABELS
from ui.components.citations import show_official, show_source

__all__ = ["FOUND_KEY", "MAX_TEXT", "area_label", "show_document", "stamp"]

# (id, quote) of the search result that was opened, as "Local version" of Search sets it.
FOUND_KEY = "documents_found"
_SHORTENED = "Text shortened. Open the source for the full text."
# Characters of a text that a list detail shows; an approval covers the full text.
MAX_TEXT = 100000
# An opened document is for reading, so it shows whole laws: the Civil Code is over 500,000
# characters. The limit only protects the browser.
_MAX_OPENED_TEXT = 2000000
_NO_AREA = "Not set"
# The first line of an article. A reference inside a sentence is written "art.".
_ARTICLE = re.compile(r"^[ \t]*Art\.[ \t\xa0]*\d", re.MULTILINE)


def stamp(when: datetime) -> str:
    return "Updated " + when.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC")


def _updated_text(value: Any) -> str:
    try:
        return stamp(datetime.fromisoformat(str(value)))
    except ValueError:
        return "Updated " + str(value)


def area_label(area: str | None) -> str:
    return _NO_AREA if area is None else AREA_LABELS.get(area, area)


def _article_start(text: str, doc_id: str) -> int:
    """Where to start the opened text: the article that holds the found quote, else 0."""
    found = st.session_state.get(FOUND_KEY)
    if found is None or found[0] != doc_id:
        return 0
    at = text.find(found[1])
    if at < 0:
        return 0
    start = text.rfind("\n", 0, at) + 1
    # A chunk opens with the last characters of the one before it, often the end of the
    # previous article. A heading that close after the start is the article of the quote.
    last = at + min(OVERLAP_CHARS, len(found[1]) - 1)
    for heading in _ARTICLE.finditer(text):
        if heading.start() > last:
            break
        start = heading.start()
    return start


def show_document(doc: dict[str, Any], *, opened: bool = False) -> None:
    st.text(str(doc["title"]))
    st.text(f"Source: {doc['source']}")
    st.text(f"Status: {doc['status']}")
    if (doc["metadata"] or {}).get("origin") == "scan":
        st.text("Text origin: Scan (read by OCR)")  # needs a closer look
    if doc.get("doc_type"):
        st.text(f"Document type: {doc['doc_type']}")
    if doc.get("area"):
        st.text(f"Area of law: {area_label(doc['area'])}")
    st.text(_updated_text(doc["last_updated"]))
    if opened:
        official, pdf, _ = st.columns(3)
        show_official(str(doc["source_url"]), official, pdf)
    else:
        show_source(str(doc["source_url"]))
    if doc["metadata"] and not opened:
        meta = json.dumps(
            doc["metadata"], indent=2, sort_keys=True, ensure_ascii=False, default=str
        )
        st.code(meta, language="json")
    text = str(doc["content"])
    limit = _MAX_OPENED_TEXT if opened else MAX_TEXT
    start = _article_start(text, str(doc["id"])) if opened else 0
    if start and st.toggle("Show from the start of the document", key="documents_from_start"):
        start = 0
    with st.container(height=400):
        st.text(text[start : start + limit])
    if len(text) - start > limit:
        st.text(_SHORTENED)

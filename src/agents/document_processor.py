"""Document processor, part 1: split a document into chunks with offsets and metadata.

No I/O. The caller stores the chunks. Every chunk is an exact slice of the document
text, so a quote can be found again in its source.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping
from datetime import date, datetime
from typing import Any, cast

from core.chunks import DocumentChunk

# Longest chunk in characters. It must stay below MAX_QUOTE_LENGTH (core.answers), because a
# chunk is shown as a quote, and small enough for models that read about 512 tokens.
MAX_CHUNK_CHARS = 1200
# Characters that two neighbour chunks share, so a sentence on a border is whole in one of them.
OVERLAP_CHARS = 150
# A break point must be in the last part of the window, so chunks do not get too short.
MIN_CHUNK_CHARS = 600

# Break points, best first: a blank line, a line end, a sentence end, any space.
_BREAKS = tuple(re.compile(p) for p in (r"\n\s*\n", r"\n", r"(?<=[.;:!?])\s", r"\s"))


def _cut(text: str, start: int) -> int:
    """Return the end of the chunk that begins at *start*."""
    limit = start + MAX_CHUNK_CHARS
    if limit >= len(text):
        return len(text)
    for pattern in _BREAKS:
        ends = [m.start() for m in pattern.finditer(text, start + MIN_CHUNK_CHARS, limit)]
        if ends:
            return ends[-1]
    return limit


def _next_start(text: str, end: int) -> int:
    """Return where the next chunk begins: inside the overlap, at the start of a word."""
    back = end - OVERLAP_CHARS
    space = re.compile(r"\s").search(text, back, end)
    return space.end() if space else back


def split_text(text: str) -> Iterator[tuple[int, int]]:
    """Yield ``(start, end)`` of each chunk in order; outer whitespace is left out."""
    start = 0
    while start < len(text):
        end = _cut(text, start)
        piece = text[start:end]
        body = piece.strip()
        if body:
            first = start + len(piece) - len(piece.lstrip())
            yield first, first + len(body)
        if end == len(text):
            return
        start = _next_start(text, end)


def _field(document: Mapping[str, Any], key: str) -> object:
    """Return the document value of *key*, else the value in its ``metadata``."""
    value = document.get(key)
    if value is not None:
        return value
    metadata = document.get("metadata")
    if not isinstance(metadata, Mapping):
        return None
    return cast("Mapping[str, object]", metadata).get(key)


def _text_field(document: Mapping[str, Any], key: str) -> str | None:
    value = _field(document, key)
    return value if isinstance(value, str) and value else None


def _date_field(document: Mapping[str, Any], key: str) -> date | None:
    """Return a date from a ``date``, a ``datetime`` or ISO text; ``None`` for other values."""
    value = _field(document, key)
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value).date()
    except ValueError:
        return None


class DocumentProcessorAgent:
    """Turns a stored document into chunks."""

    def chunk(self, document: Mapping[str, Any]) -> list[DocumentChunk]:
        """Return the chunks of *document*, a dict as ``PostgreSQLStore.get_document`` gives it.

        It needs ``id``, ``content`` and ``source_url``. ``area``, ``jurisdiction``,
        ``doc_type`` and ``published_at`` come from the document or from its ``metadata``.
        A text with no visible character gives ``[]``.
        """
        text: str = document["content"]
        area, jurisdiction, doc_type = (
            _text_field(document, key) for key in ("area", "jurisdiction", "doc_type")
        )
        doc_date = _date_field(document, "published_at")
        return [
            DocumentChunk(
                document_id=document["id"],
                position=position,
                start=start,
                end=end,
                text=text[start:end],
                source_url=document["source_url"],
                area=area,
                jurisdiction=jurisdiction,
                doc_type=doc_type,
                doc_date=doc_date,
            )
            for position, (start, end) in enumerate(split_text(text))
        ]

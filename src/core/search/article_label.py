"""The article of a law text that a quote comes from. No I/O.

A wrong article is worse than none, so every doubt gives no label. The rules are in
``docs/design/article-on-search-result/design.md``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# Characters that two neighbour chunks share (agents.document_processor.OVERLAP_CHARS).
SHARED_CHARS = 150

_ARTICLE = re.compile(
    r"^[^\S\n]*Art\.[^\S\n]*((\d{1,5})[a-z]{0,4}(?:[⁰¹²³⁴⁵⁶⁷⁸⁹]{1,3}|\^\d{1,3})?)[^\S\n]*\.",
    re.MULTILINE,
)
_ORDINAL = (
    r"(?:(?:dwudziest|trzydziest)[ayi] )?(?:pierwsz|drug|trzec|czwart|piąt|szóst|siódm|ósm"
    r"|dziewiąt|dziesiąt|jedenast|dwunast|trzynast|czternast|piętnast|dwudziest)(?:a|y|i|ia)"
)
_UNIT = re.compile(
    r"^[^\S\n]*((?:CZĘŚĆ|Część|KSIĘGA|Księga|TYTUŁ|Tytuł|DZIAŁ|Dział|ROZDZIAŁ|Rozdział"
    r"|ODDZIAŁ|Oddział)[^\S\n]+(?:(?:[IVXLCDM]+|\d+)[A-Za-z]{0,2}[⁰¹²³⁴⁵⁶⁷⁸⁹]{0,3}"
    rf"|(?i:{_ORDINAL})))[^\S\n]*$",
    re.MULTILINE,
)
_ANNEX = re.compile(r"^[^\S\n]*(?:Załącznik|ZAŁĄCZNIK)", re.MULTILINE)


@dataclass(frozen=True)
class _Heading:
    start: int
    end: int
    label: str
    number: int


def _quoted(text: str) -> list[tuple[int, int]]:
    """Spans inside matched „…”, the new wording in an amending law. An unpaired mark is ignored."""
    opened: list[int] = []
    spans: list[tuple[int, int]] = []
    for mark in re.finditer("[„”]", text):
        if mark.group() == "„":
            opened.append(mark.start())
        elif opened:
            spans.append((opened.pop(), mark.start()))
    return spans


def _outside(at: int, spans: list[tuple[int, int]]) -> bool:
    return not any(start < at < end for start, end in spans)


def article_label(text: str, quote: str) -> str | None:
    """``Art. 118 (Dział VI)`` or ``Art. 117-119`` for *quote* in *text*, else ``None``."""
    at = text.find(quote) if quote else -1
    if at < 0 or text.find(quote, at + 1) >= 0:
        return None
    quoted = _quoted(text)
    headings = [
        _Heading(m.start(), m.end(), m.group(1), int(m.group(2)))
        for m in _ARTICLE.finditer(text)
        if _outside(m.start(1), quoted)
    ]
    end = at + len(quote)
    inside = [h for h in headings if at <= h.start and text[h.end : end].strip()]
    before = [h for h in headings if h.start < at]
    # A chunk opens with the end of the one before it, so a heading that close is its article.
    near = bool(inside) and inside[0].start <= at + SHARED_CHARS
    covered = inside if near or not before else [before[-1], *inside]
    if not covered:
        return None
    first, last = covered[0], covered[-1]
    # An annex after an article ends it; one before every article says nothing.
    if any(_ANNEX.search(text, h.end, end) for h in headings if h.start <= first.start):
        return None
    # "Art. 22¹" printed as "Art. 221", or wording that is quoted without marks.
    for heading in (first, last):
        if any(h.start > heading.start and h.number < heading.number for h in headings):
            return None
    label = f"Art. {first.label}"
    if last is not first:
        label = f"{label}-{last.label}"
    units = [m for m in _UNIT.finditer(text, 0, last.start) if _outside(m.start(1), quoted)]
    above = [m for m in units if m.start() < first.start]
    if above and len(above) == len(units):
        label = f"{label} ({above[-1].group(1)})"
    return label

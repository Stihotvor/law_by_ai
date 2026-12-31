"""The article of a law text that a quote comes from. No I/O.

A wrong article is worse than none, so every doubt gives no label. The rules are in
``docs/design/article-on-search-result/design.md``.
"""

from __future__ import annotations

import re
from bisect import bisect_right
from collections import Counter
from dataclasses import dataclass

# Characters that two neighbour chunks share (agents.document_processor.OVERLAP_CHARS).
SHARED_CHARS = 150

_ARTICLE = re.compile(
    r"^[^\S\n]*Art\.[^\S\n]*((\d{1,5})[a-z]{0,4}(?:[⁰¹²³⁴⁵⁶⁷⁸⁹]{1,3}|\^\d{1,3})?)[^\S\n]*\.",
    re.MULTILINE,
)
_ORDINAL = (
    r"(?:(?:dwudziest|trzydziest)[ayi] )?(?:pierwsz|drug|trzec|czwart|piąt|szóst|siódm|ósm"
    r"|dziewiąt|dziesiąt|jedenast|dwunast|trzynast|czternast|piętnast|szesnast|siedemnast"
    r"|osiemnast|dziewiętnast|dwudziest)(?:a|y|i|ia)"
)
_UNIT_WORD = (
    r"(?:CZĘŚĆ|Część|KSIĘGA|Księga|TYTUŁ|Tytuł|DZIAŁ|Dział|ROZDZIAŁ|Rozdział|ODDZIAŁ|Oddział)"
)
_NUMBERED = rf"(?:(?:[IVXLCDM]+|\d+)[A-Za-z]{{0,2}}[⁰¹²³⁴⁵⁶⁷⁸⁹]{{0,3}}|(?i:{_ORDINAL}))"
_UNIT = re.compile(rf"^[^\S\n]*({_UNIT_WORD}[^\S\n]+{_NUMBERED})[^\S\n]*$", re.MULTILINE)
# A unit heading in a form that is not read, such as "Dział II. Umowy".
_ANY_UNIT = re.compile(rf"^[^\S\n]*{_UNIT_WORD}[^\S\n]+{_NUMBERED}(?!\w)", re.MULTILINE)
# Where the articles end: an annex, or the publisher's notes ("13)", then "Zmiany tekstu …").
_END = re.compile(
    r"^[^\S\n]*(?:Załącznik|ZAŁĄCZNIK|\d+\)[^\S\n]*\n(?:Niniejsz|Zmiany ))", re.MULTILINE
)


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
    for mark in re.finditer('[„”"]', text):
        if mark.group() == "„":
            opened.append(mark.start())
        elif opened:
            spans.append((opened.pop(), mark.start()))
    return spans


def _outside(at: int, spans: list[tuple[int, int]]) -> bool:
    return not any(start < at < end for start, end in spans)


def _in_order(numbers: list[int]) -> list[bool]:
    """True for a number that is on every longest non-decreasing run of *numbers*.

    A law numbers its articles upwards. A number off that run is quoted wording without
    marks, or "Art. 22¹" printed as "Art. 221".
    """

    def lengths(values: list[int]) -> list[int]:
        tails: list[int] = []
        found: list[int] = []
        for value in values:
            place = bisect_right(tails, value)
            tails[place : place + 1] = [value]
            found.append(place + 1)
        return found

    up = lengths(numbers)
    down = lengths([-n for n in reversed(numbers)])[::-1]
    longest = max(up, default=0)
    used = [u + d - 1 == longest for u, d in zip(up, down, strict=True)]
    at_level = Counter(u for u, on in zip(up, used, strict=True) if on)
    return [on and at_level[u] == 1 for u, on in zip(up, used, strict=True)]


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
    if _END.search(text, headings[0].end, end):
        return None
    trusted = _in_order([h.number for h in headings])
    if not all(trusted[headings.index(h)] for h in (first, last)):
        return None
    # The longest run can be the new wording itself, so a later lower number also counts.
    if any(h.start > x.start and h.number < x.number for x in (first, last) for h in headings):
        return None
    label = f"Art. {first.label}"
    if last is not first:
        label = f"{label}-{last.label}"
    units = [m for m in _UNIT.finditer(text, 0, last.start) if _outside(m.start(1), quoted)]
    above = [m for m in units if m.start() < first.start]
    stale = above and any(
        _outside(m.end() - 1, quoted) and not _UNIT.match(text, m.start())
        for m in _ANY_UNIT.finditer(text, above[-1].end(), last.start)
    )
    if above and len(above) == len(units) and not stale:
        label = f"{label} ({above[-1].group(1)})"
    return label

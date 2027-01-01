"""Layout of the act pages of the Sejm ELI API, for the HTML parser.

``act.css`` shows the heading spans as separate lines, and shows a footnote only
when the reader points at its marker. Plain tag reading glued the spans into one
word and put each footnote text into the middle of its sentence. The same page
lists all footnotes again at its end, so the inline copy is left out. Where a
footnote holds a list, the API closes the tooltip too early and the rest of the
list lands in the next heading: these ``pro-gloss-inner`` blocks are left out too.
"""

import re

from agents.fetch.shared import TextExtractor

_HEADING_CLASSES = frozenset({"head-type", "head-date", "head-title"})
_CELL_TAGS = frozenset({"td", "th"})
# Marks the footnote list, so that it does not read as a part of the last article.
_FOOTNOTES_HEADING = "Przypisy"
# What the layout may change between a footnote copy and its entry in the list.
_NOT_WORDS = re.compile(r"[\W_]+")


def _classes(attrs: list[tuple[str, str | None]]) -> set[str]:
    return set((dict(attrs).get("class") or "").split())


class ActTextExtractor(TextExtractor):
    """``TextExtractor`` for act pages; other pages come out as before, except table cells.

    A footnote marker ``<a class="gloss-link">`` is written as ``[1)]`` and its
    ``tooltip-text`` span is hidden. The caller asks ``lost_text`` after the page:
    broken markup or a missing footnote list can hide words that the list does not
    hold, and the page is then read again with ``hide_footnotes=False``.
    """

    def __init__(self, *, hide_footnotes: bool) -> None:
        super().__init__()
        self._hide = hide_footnotes
        self._in_marker = False
        self._list_divs = 0  # open <div> tags of the footnote list
        self._heading_due = False  # an empty list gets no heading
        self._listed: list[str] = []
        self._copies: list[list[str]] = []
        self._hidden = ""  # tag of the hidden element
        self._depth = 0  # open tags of that name inside it, itself included

    @property
    def lost_text(self) -> bool:
        """True when a hidden element never ended or is not in the footnote list."""
        listed = _NOT_WORDS.sub("", "".join(self._listed))
        # A set, so that many equal copies on a crafted page cost one search.
        copies = {_NOT_WORDS.sub("", "".join(copy)) for copy in self._copies}
        return self._depth > 0 or any(copy not in listed for copy in copies)

    def _starts_footnote_copy(self, tag: str, classes: set[str]) -> bool:
        if not self._hide:
            return False
        if tag == "span":
            return self._in_marker and "tooltip-text" in classes
        return tag == "div" and "pro-gloss-inner" in classes and not self._list_divs

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self._depth:
            self._depth += tag == self._hidden
            return
        classes = _classes(attrs)
        if self._starts_footnote_copy(tag, classes):
            self._hidden, self._depth = tag, 1
            self._copies.append([])
            return
        super().handle_starttag(tag, attrs)
        if tag == "div" and (self._list_divs or "gloss-section" in classes):
            self._heading_due = self._heading_due or not self._list_divs
            self._list_divs += 1
        if tag == "a" and "gloss-link" in classes:
            self._in_marker = True
        elif tag == "sup" and self._in_marker:
            super().handle_data("[")
        elif tag == "span" and classes & _HEADING_CLASSES:
            self._newline()
        elif tag in _CELL_TAGS:
            super().handle_data(" ")

    def handle_endtag(self, tag: str) -> None:
        if self._depth:
            self._depth -= tag == self._hidden
            return
        if tag == "div" and self._list_divs:
            self._list_divs -= 1
            self._heading_due = self._heading_due and self._list_divs > 0
        if tag == "sup" and self._in_marker:
            super().handle_data("]")
        elif tag == "a":
            self._in_marker = False
        super().handle_endtag(tag)

    def handle_data(self, data: str) -> None:
        if self._depth:
            self._copies[-1].append(data)
            return
        if self._list_divs:
            self._listed.append(data)
            if self._heading_due and data.strip():
                self._heading_due = False
                super().handle_data(_FOOTNOTES_HEADING)
                self._newline()
        super().handle_data(data)

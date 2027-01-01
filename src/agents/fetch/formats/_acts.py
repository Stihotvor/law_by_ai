"""Layout of the act pages of the Sejm ELI API, for the HTML parser.

``act.css`` shows the heading spans as separate lines, and shows a footnote only
when the reader points at its marker. Plain tag reading glued the spans into one
word and put each footnote text into the middle of its sentence. The same page
lists all footnotes again at its end, so the inline copy is left out. Where a
footnote holds a list, the API closes the tooltip too early and the rest of the
list lands in the next heading: these ``pro-gloss-inner`` blocks are left out too.
"""

from agents.fetch.shared import TextExtractor

_HEADING_CLASSES = frozenset({"head-type", "head-date", "head-title"})
_CELL_TAGS = frozenset({"td", "th"})
# Marks the footnote list, so that it does not read as a part of the last article.
_FOOTNOTES_HEADING = "Przypisy"


def _classes(attrs: list[tuple[str, str | None]]) -> set[str]:
    return set((dict(attrs).get("class") or "").split())


class ActTextExtractor(TextExtractor):
    """``TextExtractor`` for act pages; other pages come out as before, except table cells.

    A footnote marker ``<a class="gloss-link">`` is written as ``[1)]`` and its
    ``tooltip-text`` span is hidden. ``hidden_open`` is true when a hidden element
    never ended; the caller then reads the page again with ``hide_footnotes=False``,
    so that broken markup cannot hide the rest of an act. A page with no footnote
    list keeps everything: ``hide_footnotes`` is then false as well.
    """

    def __init__(self, *, hide_footnotes: bool) -> None:
        super().__init__()
        self._hide = hide_footnotes
        self._in_marker = False
        self._in_list = False  # the footnote list has begun
        self._hidden = ""  # tag of the hidden element
        self._depth = 0  # open tags of that name inside it, itself included

    @property
    def hidden_open(self) -> bool:
        return self._depth > 0

    def _starts_footnote_copy(self, tag: str, classes: set[str]) -> bool:
        if not self._hide:
            return False
        if tag == "span":
            return self._in_marker and "tooltip-text" in classes
        return tag == "div" and "pro-gloss-inner" in classes and not self._in_list

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self._depth:
            self._depth += tag == self._hidden
            return
        classes = _classes(attrs)
        if self._starts_footnote_copy(tag, classes):
            self._hidden, self._depth = tag, 1
            return
        super().handle_starttag(tag, attrs)
        if tag == "a" and "gloss-link" in classes:
            self._in_marker = True
        elif tag == "sup" and self._in_marker:
            super().handle_data("[")
        elif tag == "span" and classes & _HEADING_CLASSES:
            self._newline()
        elif tag == "div" and "gloss-section" in classes:
            self._in_list = True
            super().handle_data(_FOOTNOTES_HEADING)
            self._newline()
        elif tag in _CELL_TAGS:
            super().handle_data(" ")

    def handle_endtag(self, tag: str) -> None:
        if self._depth:
            self._depth -= tag == self._hidden
            return
        if tag == "sup" and self._in_marker:
            super().handle_data("]")
        elif tag == "a":
            self._in_marker = False
        super().handle_endtag(tag)

    def handle_data(self, data: str) -> None:
        if not self._depth:
            super().handle_data(data)

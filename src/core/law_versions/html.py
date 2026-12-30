"""Read the HTML of an act from the Sejm ELI API into a tree of units.

The HTML marks each article, paragraph, point and letter with a ``div`` of class ``unit``.
An amending act holds the new wording in a ``cite-box`` next to the instruction.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from html.parser import HTMLParser

__all__ = ["HEADED", "Unit", "normalize", "parse_act"]

# Kinds of units that group articles under a heading.
HEADED = frozenset({"book", "part", "titl", "bran", "chpt", "schp"})
_VOID = frozenset({"area", "br", "col", "hr", "img", "input", "link", "meta", "source", "wbr"})
_SPACE = re.compile(r"\s+")
# Marks of a footnote, such as "1)" in superscript, are not part of the wording.
# The HTML drops the space between a superscript number and the next word.
_GLUED = re.compile(r"(\^\d+)(?=[a-ząćęłńóśźż]{3})")
_FOOTNOTE = re.compile(r"footnote|fnote|gloss")


@dataclass
class _Node:
    tag: str
    classes: str = ""
    data_id: str = ""
    children: list[_Node | str] = field(default_factory=list["_Node | str"])


@dataclass
class Unit:
    """One article, paragraph, point or letter.

    ``text`` is the text of the unit itself. ``quote`` holds the new wording that an
    amending unit quotes, as units, or as plain text when it quotes only words.
    """

    kind: str
    number: str
    text: str = ""
    units: list[Unit] = field(default_factory=list["Unit"])
    quote: list[Unit] = field(default_factory=list["Unit"])
    quote_text: str = ""
    # The heading of a book, title or chapter: "Tytuł VI: Czyny niedozwolone".
    heading: str = ""

    def full_text(self) -> str:
        """The wording of the unit and its parts, one unit per line."""
        parts = [self.text, *(unit.full_text() for unit in self.units)]
        head = f"{self.kind} {self.number}: " if self.kind != "arti" else ""
        return head + "\n".join(part for part in parts if part)

    def walk(self) -> Iterator[Unit]:
        yield self
        for unit in self.units:
            yield from unit.walk()


def normalize(text: str) -> str:
    """Make two printings of one wording equal: spaces, dashes and quotation marks."""
    text = text.replace("\u2013", "-").replace("\u2014", "-").replace("”", '"').replace("„", '"')
    text = _SPACE.sub(" ", _GLUED.sub(r"\1 ", text)).strip()
    return re.sub(r" ([,.;:)])", r"\1", text)


class _Dom(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = _Node("root")
        self._stack = [self.root]

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        node = _Node(tag, values.get("class") or "", values.get("data-id") or "")
        self._stack[-1].children.append(node)
        if tag not in _VOID:
            self._stack.append(node)

    def handle_endtag(self, tag: str) -> None:
        for index in range(len(self._stack) - 1, 0, -1):
            if self._stack[index].tag == tag:
                del self._stack[index:]
                return

    def handle_data(self, data: str) -> None:
        self._stack[-1].children.append(data)


def _hidden(node: _Node) -> bool:
    return (
        node.tag in {"script", "style", "h1", "h2", "h3"}
        or "xHidden" in node.classes
        or bool(_FOOTNOTE.search(node.classes))
    )


def _plain(node: _Node) -> str:
    """Visible text of a node. A superscript number is written as ``^1``."""
    out: list[str] = []
    for child in node.children:
        if isinstance(child, str):
            out.append(child)
        elif child.tag == "br":
            out.append(" ")
        elif not _hidden(child):
            text = _plain(child)
            out.append(
                f"^{text.strip()}" if child.tag == "sup" and text.strip().isalnum() else text
            )
    return "".join(out)


def _heading(node: _Node) -> str:
    """The number and the name that a book, title or chapter prints above its articles."""
    head = next((c for c in node.children if isinstance(c, _Node) and c.tag == "h3"), None)
    if head is None:
        return ""
    lines = [
        normalize(_plain(c))
        for c in head.children
        if isinstance(c, _Node) and c.tag == "p" and not _hidden(c)
    ]
    # Some official printings put the text of an article where the name belongs.
    lines = [line for line in lines if not line.startswith("Art.")]
    return ": ".join(filter(None, lines)) or normalize(_plain(head))


def _fill(unit: Unit, node: _Node, texts: list[str], quoted: bool) -> None:
    """Add what *node* holds to *unit*; ``quoted`` is true inside a cite box."""
    for child in node.children:
        if isinstance(child, str):
            texts.append(child)
        elif "unit" in child.classes.split():
            (unit.quote if quoted else unit.units).append(_unit(child))
        elif "cite-box" in child.classes:
            words: list[str] = []
            _fill(unit, child, words, quoted=True)
            unit.quote_text = normalize(f"{unit.quote_text} {''.join(words)}")
        elif quoted and ("qmark" in child.classes or "trailer" in child.classes):
            continue
        elif child.tag == "br":
            texts.append(" ")
        elif child.tag in {
            "div",
            "span",
            "p",
            "a",
            "b",
            "i",
            "em",
            "strong",
            "table",
            "tbody",
            "tr",
            "td",
            "ul",
            "ol",
            "li",
        } and not _hidden(child):
            gap = " " if child.tag in {"div", "p", "tr", "td", "li"} else ""
            texts.append(gap)
            _fill(unit, child, texts, quoted)
            texts.append(gap)
        elif not _hidden(child):
            text = _plain(child).strip()
            if text:
                texts.append(f"^{text}" if child.tag == "sup" else text)


def _unit(node: _Node) -> Unit:
    kind = next((c[5:] for c in node.classes.split() if c.startswith("unit_")), "")
    number = node.data_id.partition("_")[2]
    unit = Unit(kind, number)
    if kind in HEADED:
        unit.heading = _heading(node)
    texts: list[str] = []
    _fill(unit, node, texts, quoted=False)
    unit.text = normalize("".join(texts))
    # Some printings wrap the text before the first paragraph in a unit with no number.
    for wrapper in [u for u in unit.units if not u.number]:
        unit.text = normalize(f"{unit.text} {wrapper.text}")
        unit.quote += wrapper.quote
        unit.quote_text = normalize(f"{unit.quote_text} {wrapper.quote_text}")
        at = unit.units.index(wrapper)
        unit.units[at : at + 1] = wrapper.units
    return unit


def parse_act(html: str) -> list[Unit]:
    """Return the top level units of the act, in order. Chapters and titles are kept."""
    dom = _Dom()
    dom.feed(html)
    dom.close()
    found: list[Unit] = []

    def visit(node: _Node) -> None:
        for child in node.children:
            if isinstance(child, str):
                continue
            if "unit" in child.classes.split():
                found.append(_unit(child))
            else:
                visit(child)

    visit(dom.root)
    return found

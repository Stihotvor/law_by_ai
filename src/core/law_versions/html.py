"""Read the HTML of an act from the Sejm ELI API into a tree of units.

The HTML marks each article, paragraph, point and letter with a ``div`` of class ``unit``.
An amending act holds the new wording in a ``cite-box`` next to the instruction.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from html.parser import HTMLParser

__all__ = ["BREAK", "HEADED", "Unit", "label", "normalize", "parse_act"]

# Kinds of units that group articles under a heading.
HEADED = frozenset({"book", "part", "titl", "bran", "chpt", "schp"})
# How a Polish act names each kind of unit; an article is named by its own heading.
_LABELS = {
    "para": "§",
    "pass": "ust.",  # nosec B105 - the unit kind of the HTML, not a password
    "pint": "pkt",
    "lett": "lit.",
    "book": "księga",
    "part": "część",
    "titl": "tytuł",
    "bran": "dział",
    "chpt": "rozdział",
    "schp": "oddział",
}
# Ends a line of a table or a formula inside ``text``; ``full_text`` turns it into a newline.
# It is not a space, so ``normalize`` keeps it.
BREAK = "\ue000"
_BREAKS = re.compile(rf"\s*{BREAK}[\s{BREAK}]*")
_SUPERSCRIPT = re.compile(r"\^(\d+)")
_DIGITS = str.maketrans("0123456789", "⁰¹²³⁴⁵⁶⁷⁸⁹")
_FORMULA = re.compile(r"\\\((.*?)\\\)", re.DOTALL)
_FRACTION = re.compile(r"\\frac\s*\{([^{}]*)\}\s*\{([^{}]*)\}|\{([^{}]*)\}\s*\\over\s*\{([^{}]*)\}")
# The signs that the formulas print.
_SYMBOLS = {"\\times": "×", "\\cdot": "·", "\\le": "≤", "\\ge": "≥", "\\%": "%"}  # noqa: RUF001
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
    colspan: int = 1
    rowspan: int = 1
    children: list[_Node | str] = field(default_factory=list["_Node | str"])


def _raised(text: str) -> str:
    """``6b^3`` as a reader sees it: ``6b³``."""
    return _SUPERSCRIPT.sub(lambda m: m[1].translate(_DIGITS), text)


def label(kind: str, number: str) -> str:
    """The name of a unit as the act writes it: ``§ 2``, ``pkt 2¹``."""
    # The HTML gives a letter "i" no kind of its own.
    name = _LABELS.get(kind) or ("lit." if number.isalpha() else "")
    return _raised(f"{name} {number.replace('_', '^')}".strip())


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
        named = self.kind != "arti" and self.number
        head = f"{label(self.kind, self.number)}: " if named else ""
        text = "\n".join(part for part in parts if part)
        return head + _raised(_BREAKS.sub("\n", text))

    def walk(self) -> Iterator[Unit]:
        yield self
        for unit in self.units:
            yield from unit.walk()


def normalize(text: str) -> str:
    """Make two printings of one wording equal: spaces, dashes and quotation marks."""
    text = text.replace("\u2013", "-").replace("\u2014", "-").replace("”", '"').replace("„", '"')
    text = _SPACE.sub(" ", _GLUED.sub(r"\1 ", text)).strip()
    return re.sub(r" ([,.;:)])", r"\1", text)


def _span(value: str | None) -> int:
    return int(value) if value and value.isdecimal() and 0 < int(value) <= 100 else 1


class _Dom(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = _Node("root")
        self._stack = [self.root]

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        node = _Node(
            tag,
            values.get("class") or "",
            values.get("data-id") or "",
            _span(values.get("colspan")),
            _span(values.get("rowspan")),
        )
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


def _inside(node: _Node, tag: str) -> Iterator[_Node]:
    """The nearest descendants of *node* with *tag*."""
    for child in node.children:
        if isinstance(child, _Node):
            if child.tag == tag:
                yield child
            else:
                yield from _inside(child, tag)


def _has_units(node: _Node) -> bool:
    """Whether a numbered unit or a quotation is inside: its label must not be lost."""
    return any(
        isinstance(c, _Node)
        and ("unit" in c.classes.split() or "cite-box" in c.classes or _has_units(c))
        for c in node.children
    )


def _table(node: _Node) -> list[str]:
    """One line for each row of a table of data; empty for a table that only sets a layout.

    A merged cell is written once, at its first place. A column with no words is dropped.
    """
    if any(_inside(node, "table")) or _has_units(node):
        return []
    grid: dict[tuple[int, int], str] = {}
    rows = list(_inside(node, "tr"))
    for at, row in enumerate(rows):
        column = 0
        for cell in (c for c in row.children if isinstance(c, _Node) and c.tag in {"td", "th"}):
            while (at, column) in grid:
                column += 1
            for down in range(cell.rowspan):
                for right in range(cell.colspan):
                    grid[at + down, column + right] = ""
            grid[at, column] = normalize(_plain(cell))
            column += cell.colspan
    columns = sorted({column for (_, column), words in grid.items() if words})
    if len(columns) < 2:
        return []
    return [
        "| " + " | ".join(grid.get((at, column)) or "-" for column in columns) + " |"
        for at in range(len(rows))
        if any(grid.get((at, column)) for column in columns)
    ]


def _formula(match: re.Match[str]) -> str:
    """The LaTeX of the few formulas that the acts print, as plain text.

    A formula with a command that is not known stays as it is printed: a guess could
    change what it computes.
    """

    def part(text: str) -> str:
        text = text.strip()
        return f"({text})" if re.search(r"[\s+\-*/]", text) else text

    text, found = match[1], 1
    while found:
        text, found = _FRACTION.subn(
            lambda m: f"{part(m[1] or m[3] or '')} / {part(m[2] or m[4] or '')}", text
        )
    for command, symbol in _SYMBOLS.items():
        # "\le" must not match inside "\left" or "\leq".
        end = r"(?![A-Za-z])" if command[-1].isalpha() else ""
        text = re.sub(re.escape(command) + end, symbol, text)
    if "\\" in text or "_{" in text or "^{" in text or "}^" in match[1]:
        return f"{BREAK}{match[1].strip()}{BREAK}"
    return f"{BREAK}{text.replace('{', '').replace('}', '').strip()}{BREAK}"


def _clean(text: str) -> str:
    """The wording of a unit from its pieces of text."""
    return normalize(_FORMULA.sub(_formula, text)).strip(f"{BREAK} ")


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
            unit.quote_text = _clean(f"{unit.quote_text} {''.join(words)}")
        elif quoted and ("qmark" in child.classes or "trailer" in child.classes):
            continue
        elif child.tag == "br":
            texts.append(" ")
        elif child.tag == "table" and not _hidden(child) and (rows := _table(child)):
            texts.append(BREAK + BREAK.join(rows) + BREAK)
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
    unit.text = _clean("".join(texts))
    # Some printings wrap the text before the first paragraph in a unit with no number.
    for wrapper in [u for u in unit.units if not u.number]:
        gap = BREAK if wrapper.text.startswith(("|", "\\(")) else " "
        unit.text = _clean(f"{unit.text}{gap}{wrapper.text}")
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

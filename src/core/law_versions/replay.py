"""Apply operations to a consolidated text and compare the result with the next one."""

from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field
from datetime import date

from core.law_versions.amendments import Kind, Operation
from core.law_versions.html import BREAK, Unit, label, normalize

__all__ = [
    "REPEALED",
    "UNCHANGED",
    "Replay",
    "Version",
    "articles_of",
    "places_of",
    "replay",
    "verify",
    "wording_key",
]

# How a consolidated text prints a repealed provision.
REPEALED = "(uchylony)"
# A replacement by the same words: the first text already printed the new wording.
UNCHANGED = "changes nothing"


@dataclass(frozen=True)
class Version:
    """The wording of an article from ``valid_from`` until ``valid_to`` (exclusive).

    ``valid_from=None`` is the wording of the first checkpoint, with an unknown start.
    """

    article: str
    valid_from: date | None
    valid_to: date | None
    text: str | None  # None: the article did not exist
    source: str = ""


@dataclass
class Replay:
    articles: dict[str, Unit]
    versions: dict[str, list[Version]]
    failed: list[tuple[Operation, str]] = field(default_factory=list[tuple[Operation, str]])
    # Articles whose first wording is not as the first text prints it.
    trimmed: set[str] = field(default_factory=set[str])


def articles_of(units: list[Unit]) -> dict[str, Unit]:
    """The articles of an act by number, without chapters and titles."""
    found: dict[str, Unit] = {}
    for top in units:
        for unit in top.walk():
            if unit.kind == "arti":
                found.setdefault(unit.number, unit)
    return found


def places_of(units: list[Unit], trail: tuple[str, ...] = ()) -> dict[str, str]:
    """The headings above each article, outermost first."""
    found: dict[str, str] = {}
    for unit in units:
        if unit.kind == "arti":
            found.setdefault(unit.number, " / ".join(trail))
        else:
            below = (*trail, unit.heading) if unit.heading else trail
            for number, place in places_of(unit.units, below).items():
                found.setdefault(number, place)
    return found


def article_order(number: str) -> list[tuple[int, str]]:
    """Order of unit and article numbers: 2 < 2_1 (or 2^1) < 2a < 3."""
    return [
        (int(digits or 0), letters)
        for digits, letters in re.findall(r"(\d*)([a-z]*)", number)
        if digits or letters
    ]


def _find(parent: Unit, kind: str, number: str) -> Unit | None:
    return next((u for u in parent.units if u.kind == kind and u.number == number), None)


def _insert(siblings: list[Unit], unit: Unit) -> None:
    at = next(
        (
            i
            for i, u in enumerate(siblings)
            if u.kind == unit.kind and article_order(u.number) > article_order(unit.number)
        ),
        len(siblings),
    )
    siblings.insert(at, unit)


def _sentences(text: str) -> list[str]:
    abbreviations = "".join(
        rf"(?<!\b{a}\.)"
        for a in ("art", "ust", "pkt", "poz", "nr", "r", "lit", "Dz", "U", "tj", "np")
    )
    return re.split(rf"(?<=\.){abbreviations} (?=[A-ZĄĆĘŁŃÓŚŹŻ])", text)


def _replace_words(unit: Unit, old: str, new: str) -> int:
    if old in {".", ",", ";"}:
        last = list(unit.walk())[-1]
        if not last.text.endswith(old):
            return 0
        last.text = last.text[:-1] + new
        return 1
    # Whole words and numbers only: "10 lat" is not a part of "110 lat".
    left = r"(?<!\w)" if old[:1].isalnum() else ""
    right = r"(?!\w)" if old[-1:].isalnum() else ""
    pattern = re.compile(f"{left}{re.escape(old)}{right}")
    count = sum(len(pattern.findall(part.text)) for part in unit.walk())
    if count == 1:  # change nothing unless the operand is certain
        for part in unit.walk():
            part.text = pattern.sub(lambda _: new, part.text)
    return count


def _repeal(unit: Unit) -> None:
    unit.text, unit.units = REPEALED, []


def _same(one: Unit, other: Unit) -> bool:
    return normalize(one.full_text()) == normalize(other.full_text())


def _apply(articles: dict[str, Unit], op: Operation) -> str:
    """Apply one operation; return why it failed, or ``""``."""
    if op.kind is Kind.UNPARSED or not op.path or op.path[0][0] != "arti":
        return "instruction not parsed"
    number = op.article
    if len(op.path) == 1 and op.kind in {Kind.REPLACE, Kind.INSERT, Kind.DELETE}:
        if op.kind is Kind.DELETE:
            if number not in articles:
                return "article not found"
            _repeal(articles[number])
            return ""
        if (number in articles) != (op.kind is Kind.REPLACE):
            return "article exists" if op.kind is Kind.INSERT else "article not found"
        if op.kind is Kind.REPLACE and _same(articles[number], op.units[0]):
            return UNCHANGED
        articles[number] = copy.deepcopy(op.units[0])
        return ""
    if number not in articles:
        return "article not found"
    node = articles[number]
    steps = list(op.path[1:])
    for kind, child in steps[:-1] if op.kind is not Kind.SENTENCE else steps:
        found = _find(node, kind, child)
        if found is None:
            return f"{label(kind, child)} not found"
        node = found
    if op.kind is Kind.SENTENCE:
        if BREAK in node.text:  # a sentence cannot be told apart from a table or formula
            return "sentence beside a table or formula"
        parts = _sentences(node.text)
        if op.sentence > len(parts):
            return "sentence not found"
        parts[op.sentence - 1 : op.sentence] = [op.new] if op.new else []
        node.text = " ".join(parts)
        return ""
    if op.kind is Kind.WORDS:
        if steps:
            kind, child = steps[-1]
            target = _find(node, kind, child)
            if not op.old:  # "the text so far becomes § 1"
                if target:  # already a paragraph in the checkpoint
                    return ""
                if node.units or not node.text:
                    return "text cannot become a paragraph"
                node.units, node.text = [Unit(kind, child, node.text)], ""
                return ""
            if target is None:
                return f"{label(kind, child)} not found"
            node = target
        return "" if _replace_words(node, op.old, op.new) == 1 else "words not found once"
    kind, child = steps[-1]
    current = _find(node, kind, child)
    if (current is None) != (op.kind is Kind.INSERT):
        return f"{label(kind, child)} " + ("exists" if op.kind is Kind.INSERT else "not found")
    if op.kind is Kind.DELETE and current is not None:
        _repeal(current)
    elif current is not None:
        if len(op.units) == 1 and _same(current, op.units[0]):
            return UNCHANGED
        at = node.units.index(current)
        node.units[at : at + 1] = [copy.deepcopy(u) for u in op.units]
    else:
        _insert(node.units, copy.deepcopy(op.units[0]))
    return ""


def _drop_printed(articles: dict[str, Unit], op: Operation) -> None:
    """Take out wording that the first text prints ahead of the date that *op* adds it."""
    if op.kind is not Kind.INSERT or op.article not in articles:
        return
    if len(op.path) == 1:
        if _same(articles[op.article], op.units[0]):
            del articles[op.article]
        return
    node: Unit | None = articles[op.article]
    for kind, number in op.path[1:-1]:
        node = _find(node, kind, number) if node else None
    current = _find(node, *op.path[-1]) if node else None
    if node and current and _same(current, op.units[0]):
        node.units.remove(current)


def replay(base: dict[str, Unit], ops: list[Operation], after: date, until: date) -> Replay:
    """Apply the operations that take effect after *after* and not after *until*."""
    articles = copy.deepcopy(base)
    due = [op for op in ops if op.effective is None or after < op.effective <= until]
    # Also changes after ``until``: a consolidated text prints some of them early.
    trimmed: set[str] = set()
    for op in ops:
        if op.effective is not None and op.effective > after:
            _drop_printed(articles, op)
            number = op.article
            if number in base and (
                number not in articles or not _same(articles[number], base[number])
            ):
                trimmed.add(number)
    versions = {n: [Version(n, None, None, a.full_text())] for n, a in articles.items()}
    result = Replay(articles, versions, trimmed=trimmed)
    for op in sorted(due, key=lambda o: o.effective or date.max):
        reason = "date not parsed" if op.effective is None else _apply(articles, op)
        if reason:
            result.failed.append((op, reason))
            continue
        number = op.article
        text = articles[number].full_text()
        history = versions.setdefault(number, [Version(number, None, None, None)])
        if history[-1].valid_from == op.effective:
            sources = "; ".join(filter(None, (history[-1].source, op.source)))
            history[-1] = Version(number, op.effective, None, text, sources)
            continue
        last = history[-1]
        history[-1] = Version(number, last.valid_from, op.effective, last.text, last.source)
        history.append(Version(number, op.effective, None, text, op.source))
    return result


def wording_key(text: str) -> str:
    """Normalized wording without the paragraph number 1, which some printings leave out."""
    return re.sub(r"(?<!\S)(?:§|ust\.) 1: ?", "", text)


def verify(
    result: dict[str, Unit], checkpoint: dict[str, Unit], ahead: dict[str, Unit] | None = None
) -> list[str]:
    """Numbers of the articles whose wording differs from the next consolidated text.

    A consolidated text also prints wording that is not yet in force. ``ahead`` is the result
    with those later operations applied; an article may match either.
    """

    def wording(articles: dict[str, Unit], number: str) -> str | None:
        unit = articles.get(number)
        return wording_key(normalize(unit.full_text())) if unit else None

    return sorted(
        (
            n
            for n in result.keys() | checkpoint.keys()
            if wording(checkpoint, n) not in {wording(result, n), wording(ahead or result, n)}
        ),
        key=article_order,
    )

"""Apply operations to a consolidated text and compare the result with the next one."""

from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field
from datetime import date

from core.law_versions.amendments import Kind, Operation
from core.law_versions.html import Unit, normalize

__all__ = ["REPEALED", "Replay", "Version", "articles_of", "replay", "verify"]

# How a consolidated text prints a repealed provision.
REPEALED = "(uchylony)"
# The wording was in the first checkpoint before it took effect.
_PRINTED = "printed"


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


def articles_of(units: list[Unit]) -> dict[str, Unit]:
    """The articles of an act by number, without chapters and titles."""
    found: dict[str, Unit] = {}
    for top in units:
        for unit in top.walk():
            if unit.kind == "arti":
                found.setdefault(unit.number, unit)
    return found


def _key(number: str) -> list[tuple[int, str]]:
    """Order of unit numbers: 2 < 2_1 < 2a < 3."""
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
            if u.kind == unit.kind and _key(u.number) > _key(unit.number)
        ),
        len(siblings),
    )
    siblings.insert(at, unit)


def _sentences(text: str) -> list[str]:
    abbreviations = r"(?<!\bart)(?<!\bust)(?<!\bpkt)(?<!\bpoz)(?<!\bnr)(?<!\br)(?<!\blit)"
    return re.split(rf"{abbreviations}(?<=\.) (?=[A-ZĄĆĘŁŃÓŚŹŻ])", text)


def _replace_words(unit: Unit, old: str, new: str) -> int:
    if old in {".", ",", ";"}:
        last = list(unit.walk())[-1]
        if not last.text.endswith(old):
            return 0
        last.text = last.text[:-1] + new
        return 1
    count = 0
    for part in unit.walk():
        count += part.text.count(old)
        part.text = part.text.replace(old, new)
    return count


def _repeal(unit: Unit) -> None:
    unit.text, unit.units = REPEALED, []


def _same(one: Unit, other: Unit) -> bool:
    return normalize(one.full_text()) == normalize(other.full_text())


def _apply(articles: dict[str, Unit], op: Operation) -> str:
    """Apply one operation; return why it failed, ``_PRINTED``, or ``""``."""
    if op.kind is Kind.UNPARSED or not op.path or op.path[0][0] != "arti":
        return "instruction not parsed"
    number = op.article
    if len(op.path) == 1 and op.kind in {Kind.REPLACE, Kind.INSERT, Kind.DELETE}:
        if op.kind is Kind.DELETE:
            if number not in articles:
                return "article not found"
            _repeal(articles[number])
            return ""
        if op.kind is Kind.INSERT and number in articles and _same(articles[number], op.units[0]):
            return _PRINTED
        if (number in articles) != (op.kind is Kind.REPLACE):
            return "article exists" if op.kind is Kind.INSERT else "article not found"
        articles[number] = copy.deepcopy(op.units[0])
        return ""
    if number not in articles:
        return "article not found"
    node = articles[number]
    steps = list(op.path[1:])
    for kind, child in steps[:-1] if op.kind is not Kind.SENTENCE else steps:
        found = _find(node, kind, child)
        if found is None:
            return f"{kind} {child} not found"
        node = found
    if op.kind is Kind.SENTENCE:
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
                return f"{kind} {child} not found"
            node = target
        return "" if _replace_words(node, op.old, op.new) == 1 else "words not found once"
    kind, child = steps[-1]
    current = _find(node, kind, child)
    if op.kind is Kind.INSERT and current is not None and _same(current, op.units[0]):
        return _PRINTED
    if (current is None) != (op.kind is Kind.INSERT):
        return f"{kind} {child} " + ("exists" if op.kind is Kind.INSERT else "not found")
    if op.kind is Kind.DELETE and current is not None:
        _repeal(current)
    elif current is not None:
        at = node.units.index(current)
        node.units[at : at + 1] = [copy.deepcopy(u) for u in op.units]
    else:
        _insert(node.units, copy.deepcopy(op.units[0]))
    return ""


def _without(article: Unit, path: tuple[tuple[str, str], ...]) -> str | None:
    """The article before the unit at *path* was added; ``None`` for a whole article."""
    if len(path) == 1:
        return None
    before = copy.deepcopy(article)
    node = before
    for kind, number in path[1:-1]:
        node = _find(node, kind, number) or node
    node.units = [u for u in node.units if (u.kind, u.number) != path[-1]]
    return before.full_text()


def replay(base: dict[str, Unit], ops: list[Operation], after: date, until: date) -> Replay:
    """Apply the operations that take effect after *after* and not after *until*."""
    articles = copy.deepcopy(base)
    versions = {n: [Version(n, None, None, a.full_text())] for n, a in base.items()}
    result = Replay(articles, versions)
    due = [op for op in ops if op.effective is None or after < op.effective <= until]
    for op in sorted(due, key=lambda o: o.effective or date.max):
        reason = "date not parsed" if op.effective is None else _apply(articles, op)
        if reason == _PRINTED:
            number = op.article
            old = _without(articles[number], op.path)
            versions[number] = [
                Version(number, None, op.effective, old),
                Version(number, op.effective, None, articles[number].full_text(), op.source),
            ]
            continue
        if reason:
            result.failed.append((op, reason))
            continue
        number = op.article
        text = articles[number].full_text()
        history = versions.setdefault(number, [])
        if history and history[-1].valid_from == op.effective:
            history[-1] = Version(number, op.effective, None, text, history[-1].source)
            continue
        if history:
            last = history[-1]
            history[-1] = Version(number, last.valid_from, op.effective, last.text, last.source)
        history.append(Version(number, op.effective, None, text, op.source))
    return result


def verify(
    result: dict[str, Unit], checkpoint: dict[str, Unit], ahead: dict[str, Unit] | None = None
) -> list[str]:
    """Numbers of the articles whose wording differs from the next consolidated text.

    A consolidated text also prints wording that is not yet in force. ``ahead`` is the result
    with those later operations applied; an article may match either.
    """

    def wording(articles: dict[str, Unit], number: str) -> str | None:
        unit = articles.get(number)
        # Some printings leave out the number of the first paragraph.
        return re.sub(r"\b(para|pass) 1: ?", "", normalize(unit.full_text())) if unit else None

    return sorted(
        (
            n
            for n in result.keys() | checkpoint.keys()
            if wording(checkpoint, n) not in {wording(result, n), wording(ahead or result, n)}
        ),
        key=_key,
    )

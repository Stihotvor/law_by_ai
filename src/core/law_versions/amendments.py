"""The operations that an amending act makes on one law.

The wording of instructions is regular, but not all of it is parsed. An instruction that is
not parsed becomes an ``UNPARSED`` operation, so that a person can review the article.
"""

from __future__ import annotations

import itertools
import re
from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum
from typing import TypedDict

from core.law_versions.dates import effective_dates
from core.law_versions.html import Unit, normalize

__all__ = ["Kind", "Operation", "operations"]


class Kind(StrEnum):
    REPLACE = "replace"
    INSERT = "insert"
    DELETE = "delete"
    WORDS = "words"
    SENTENCE = "sentence"
    UNPARSED = "unparsed"


@dataclass(frozen=True)
class Operation:
    """One change. ``path`` leads from the article to the target, as (kind, number)."""

    kind: Kind
    path: tuple[tuple[str, str], ...]
    effective: date | None
    source: str  # "art. 1 pkt 2" of the amending act
    instruction: str
    units: list[Unit] = field(default_factory=list[Unit], compare=False)
    old: str = ""
    new: str = ""
    sentence: int = 0

    @property
    def article(self) -> str:
        return self.path[0][1] if self.path else ""


_LABELS = {"art.": "arti", "§": "para", "ust.": "pass", "pkt": "pint", "lit.": "lett"}
_NUMBER = r"(?:\d+[a-z]*(?:\^\d+)?|[a-z]{1,2}\b)"
_LOCATOR = re.compile(rf"(?<!\w)(art\.|§|ust\.|pkt|lit\.) ?({_NUMBER})")
_LIST = rf"{_NUMBER}(?:(?:, | i | oraz |-)(?:(?:§|pkt|art\.|ust\.|lit\.) )?{_NUMBER})*"
_ADD = re.compile(
    rf"(?:po (?:art\.|§|ust\.|pkt|lit\.) {_NUMBER} )?dodaje się (art\.|§|ust\.|pkt|lit\.) {_LIST}"
)
_DELETE_AFTER = re.compile(rf"uchyla się (art\.|§|ust\.|pkt|lit\.) ({_LIST})")
_DELETE_BEFORE = re.compile(rf"(art\.|§|ust\.|pkt|lit\.) ({_NUMBER}) uchyla się")
_WORDS = re.compile(r'wyraz(?:y)? "([^"]+)" zastępuje się wyraz(?:ami|em) "([^"]+)"')
_ORDINALS = ["pierwsze", "drugie", "trzecie", "czwarte", "piąte", "szóste"]
_SENTENCE = re.compile(
    rf"zdanie ({'|'.join(_ORDINALS)}) (otrzymuje brzmienie|skreśla się)|"
    rf"skreśla się zdanie ({'|'.join(_ORDINALS)})"
)
_PUNCT = {"kropkę": ".", "średnik": ";", "średnikiem": ";", "przecinek": ",", "przecinkiem": ","}
_SWAP = re.compile(r"(kropkę|średnik|przecinek) zastępuje się (średnikiem|przecinkiem)")
_AS_FIRST = re.compile(r"dotychczasową treść oznacza się jako (§|ust\.) 1")


class _Base(TypedDict):
    effective: date | None
    source: str


class _Op(_Base):
    instruction: str


def _number(raw: str) -> str:
    return raw.replace("^", "_")


def _clean(text: str) -> str:
    """One form of quotation mark."""
    return text.replace("„", '"').replace("”", '"')


def _extend(path: tuple[tuple[str, str], ...], text: str) -> tuple[tuple[str, str], ...]:
    """Add the locators of *text* to the inherited *path*; a higher level resets the rest."""
    order = ["arti", "pass", "para", "pint", "lett"]
    result = list(path)
    # A quoted operand such as "art. 2" is not a locator.
    for label, raw in _LOCATOR.findall(re.sub(r'"[^"]*"', "", text)):
        kind = _LABELS[label]
        result = [step for step in result if order.index(step[0]) < order.index(kind)]
        result.append((kind, _number(raw)))
    return tuple(result)


def _expand(listed: str) -> list[str] | None:
    """Each number of ``1-3 i 5``; ``None`` when a range is not plain numbers."""
    numbers: list[str] = []
    for part in re.split(r", | i | oraz ", re.sub(r"(?:§|pkt|art\.|ust\.|lit\.) ", "", listed)):
        low, dash, high = part.partition("-")
        if not dash:
            numbers.append(low)
        elif low.isdigit() and high.isdigit() and int(low) < int(high):
            numbers.extend(str(n) for n in range(int(low), int(high) + 1))
        else:
            return None
    return numbers


def _split(instruction: str) -> tuple[str, str]:
    """Split into the location and the verb part."""
    verbs = ("otrzymuj", "dodaje się", "uchyla się", "zastępuje się", "dotychczasową", "skreśla")
    at = min((i for v in verbs if (i := instruction.find(v)) >= 0), default=len(instruction))
    head = instruction[:at]
    if after := re.search(r"\bpo (?:art\.|§|ust\.|pkt|lit\.) \S+ ?$", head):
        head = head[: after.start()]
    return head, instruction[at:]


def _leaf(unit: Unit, path: tuple[tuple[str, str], ...], base: _Base) -> list[Operation]:
    text = _clean(unit.text)
    head, _ = _split(text)
    path = _extend(path, head)
    op = _Op(effective=base["effective"], source=base["source"], instruction=text)
    found: list[Operation] = []
    if not text:
        return []
    if swap := _SWAP.search(text):
        added = _ADD.search(text)
        if added and unit.quote:
            # the point before the added ones gets the new punctuation
            first = unit.quote[0]
            if path and path[-1][0] == first.kind:  # the instruction names the point
                target = path
                path = path[:-1]
            else:
                previous = str(int(first.number) - 1) if first.number.isdigit() else ""
                target = (*path, (first.kind, previous))
            found.append(
                Operation(
                    Kind.WORDS, target, old=_PUNCT[swap.group(1)], new=_PUNCT[swap.group(2)], **op
                )
            )
    if as_first := _AS_FIRST.search(text):
        label = as_first.group(1)
        found.append(Operation(Kind.WORDS, (*path, (_LABELS[label], "1")), **op))
    if sentence := _SENTENCE.search(text):
        number = _ORDINALS.index(sentence.group(1) or sentence.group(3)) + 1
        replaced = sentence.group(2) == "otrzymuje brzmienie"
        found.append(
            Operation(
                Kind.SENTENCE, path, sentence=number, new=unit.quote_text if replaced else "", **op
            )
        )
    elif "otrzymuj" in text and unit.quote:
        base_path = path[:-1] if path and path[-1][0] == unit.quote[0].kind else path
        found.extend(
            Operation(Kind.REPLACE, (*base_path, (part.kind, part.number)), units=[part], **op)
            for part in unit.quote
        )
    if _ADD.search(text) and unit.quote:
        found.extend(
            Operation(Kind.INSERT, (*path, (part.kind, part.number)), units=[part], **op)
            for part in unit.quote
        )
    if delete := _DELETE_AFTER.search(text):
        label, numbers = delete.groups()
        listed = _expand(numbers)
        if listed is None:
            return [Operation(Kind.UNPARSED, path, **op)]
        for raw in listed:
            step = (_LABELS[label], _number(raw))
            found.append(
                Operation(
                    Kind.DELETE, (*_extend(path, ""), step) if label != "art." else (step,), **op
                )
            )
    elif _DELETE_BEFORE.search(text):
        found.append(Operation(Kind.DELETE, _extend(path, text), **op))
    changes = list(_WORDS.finditer(text))
    # "w ust. 1 ... a w ust. 2 ...": a later change names its own target, which the one
    # path of the instruction cannot give it. Each named target then waits for review.
    between = [text[a.end() : b.start()] for a, b in itertools.pairwise(changes)]
    if targets := [part for part in between if _LOCATOR.search(re.sub(r'"[^"]*"', "", part))]:
        paths = dict.fromkeys([path, *(_extend(path, part) for part in targets)])
        return [Operation(Kind.UNPARSED, target, **op) for target in paths]
    for change in changes:
        old, new = change.groups()
        found.append(Operation(Kind.WORDS, path, old=old, new=new, **op))
    return found or [Operation(Kind.UNPARSED, path, **op)]


def _walk(unit: Unit, path: tuple[tuple[str, str], ...], base: _Base) -> list[Operation]:
    if not unit.units:
        return _leaf(unit, path, base)
    inner = _extend(path, _split(_clean(unit.text))[0])
    return [op for child in unit.units for op in _walk(child, inner, base)]


def operations(articles: list[Unit], law_title: str, published: date) -> list[Operation]:
    """The operations on one law, named by its title, ``Ustawa z dnia ... r. - ...``."""
    title = normalize(law_title).removeprefix("Ustawa ").rstrip(".")
    day, year_mark, subject = title.partition(" r. ")
    # The dash after the year is not in every title: the Labour Code is listed without
    # it, and its amending acts write it.
    name = re.escape(title)
    if year_mark:
        name = rf"{re.escape(day)} r\. (?:- )?{re.escape(subject.removeprefix('- '))}"
    dates = effective_dates(articles, published)
    found: list[Operation] = []
    for article in articles:
        head = _clean(article.text)
        named = re.match(rf"W ustawie {name}\b", head)
        if not named:
            continue
        points = article.units or [article]
        for point in points:
            number = point.number if point is not article else ""
            base = _Base(
                effective=dates.of(article.number, number),
                source=f"art. {article.number}" + (f" pkt {number}" if number else ""),
            )
            if point is article:
                rest = head[named.end() :]
                inline = Unit(
                    "arti",
                    article.number,
                    rest[rest.find("w art.") :] if "w art." in rest else rest,
                    quote=article.quote,
                    quote_text=article.quote_text,
                )
                found.extend(_leaf(inline, (), base))
            else:
                found.extend(_walk(point, (), base))
    return found

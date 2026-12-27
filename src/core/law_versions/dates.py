"""When the changes of an amending act take effect, from its entry into force article."""

from __future__ import annotations

import calendar
import re
from dataclasses import dataclass
from datetime import date, timedelta

from core.law_versions.html import Unit

__all__ = ["EffectiveDates", "effective_dates"]

_MONTHS = [
    "stycznia",
    "lutego",
    "marca",
    "kwietnia",
    "maja",
    "czerwca",
    "lipca",
    "sierpnia",
    "września",
    "października",
    "listopada",
    "grudnia",
]
_WORDS = {
    "dwóch": 2,
    "trzech": 3,
    "czterech": 4,
    "pięciu": 5,
    "sześciu": 6,
    "siedmiu": 7,
    "dziewięciu": 9,
    "dwunastu": 12,
    "czternastu": 14,
    "trzydziestu": 30,
}
_ENTRY = re.compile(r"\bwchodz[ią] w życie\b")
_AFTER = re.compile(
    rf"po upływie (?:(\d+|{'|'.join(_WORDS)}) )?(dni|miesiąca|miesięcy|roku) od dnia ogłoszenia"
)
_FIXED = re.compile(rf"z dniem (\d{{1,2}}) ({'|'.join(_MONTHS)}) (\d{{4}})")
_REF = re.compile(
    r"art\. (\d+(?:\^\d+)?)((?: pkt [\d^]+(?:-[\d^]+)?(?:(?:, | i | oraz )[\d^]+)*)?)"
)


@dataclass(frozen=True)
class EffectiveDates:
    """The main date and the dates of the excepted units, by (article, point or ``""``)."""

    main: date | None
    exceptions: dict[tuple[str, str], date | None]

    def of(self, article: str, point: str) -> date | None:
        """The date of one unit of the amending act; ``None`` when it was not parsed."""
        for key in ((article, point), (article, "")):
            if key in self.exceptions:
                return self.exceptions[key]
        return self.main


def _add_months(start: date, months: int) -> date:
    year, month = divmod(start.month - 1 + months, 12)
    year, month = start.year + year, month + 1
    return date(year, month, min(start.day, calendar.monthrange(year, month)[1]))


def _when(text: str, published: date) -> date | None:
    """The date in one clause of the article, or ``None``."""
    if match := _AFTER.search(text):
        raw, unit = match.group(1) or "1", match.group(2)
        count = int(raw) if raw.isdigit() else _WORDS[raw]
        if unit == "dni":
            return published + timedelta(days=count + 1)
        return _add_months(published, count * (12 if unit == "roku" else 1)) + timedelta(days=1)
    if match := _FIXED.search(text):
        day, month, year = match.groups()
        return date(int(year), _MONTHS.index(month) + 1, int(day))
    if "z dniem następującym po dniu ogłoszenia" in text:
        return published + timedelta(days=1)
    if "z dniem ogłoszenia" in text:
        return published
    return None


def _points(listed: str) -> list[str]:
    points: list[str] = []
    for part in re.split(r", | i | oraz ", listed.removeprefix(" pkt ")):
        low, dash, high = part.partition("-")
        if dash and low.isdigit() and high.isdigit():
            points.extend(str(n) for n in range(int(low), int(high) + 1))
        elif part:
            points.append(part.replace("^", "_"))
    return points


def _exceptions(clause: str, published: date) -> dict[tuple[str, str], date | None]:
    """``art. 1 pkt 1-3 i art. 3 pkt 10, które wchodzą w życie ...``."""
    listed = _ENTRY.split(clause)[0]
    found: dict[tuple[str, str], date | None] = {}
    for article, points in _REF.findall(listed):
        for point in _points(points) if points else [""]:
            found[(article.replace("^", "_"), point)] = _when(clause, published)
    return found


def effective_dates(articles: list[Unit], published: date) -> EffectiveDates:
    """Read the last article that says when the act enters into force."""
    entry = next((a for a in reversed(articles) if _ENTRY.search(a.text)), None)
    if entry is None:
        return EffectiveDates(None, {})
    head, sep, tail = entry.text.partition("z wyjątkiem")
    clauses = [tail] if tail.strip(" :") else []
    clauses += [unit.text for unit in entry.units] if sep else []
    exceptions: dict[tuple[str, str], date | None] = {}
    for clause in clauses:
        exceptions.update(_exceptions(clause, published))
    return EffectiveDates(_when(head, published), exceptions)

"""Which articles of a law read differently on two days.

Only the two days are compared. A difference is named only when the stored history supports
both wordings; every other article is ``UNCERTAIN``.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from core.law_versions.build import ArticleVersion, StartBasis, Status, next_start
from core.law_versions.html import normalize
from core.law_versions.replay import REPEALED, wording_key

__all__ = ["ArticleChange", "ChangeKind", "Comparison", "NotCoveredError", "compare_dates"]


class ChangeKind(StrEnum):
    CHANGED = "changed"
    ADDED = "added"
    REPEALED = "repealed"
    REMOVED = "removed"  # a later consolidated text lacks the article
    UNCERTAIN = "uncertain"


@dataclass(frozen=True)
class ArticleChange:
    article: str
    kind: ChangeKind
    before: ArticleVersion | None  # the row in force on the first day, if any
    after: ArticleVersion | None


@dataclass(frozen=True)
class Comparison:
    changes: list[ArticleChange]
    # Articles with no listed change where a wording is not yet confirmed.
    unconfirmed: int


class NotCoveredError(ValueError):
    """A day outside the stored history, or the days in the wrong order."""

    def __init__(self, first_day: date, known_until: date) -> None:
        super().__init__("days outside the history")
        self.first_day = first_day
        self.known_until = known_until


def _order(article: str) -> list[tuple[int, str]]:
    return [(int(n or 0), letters) for n, letters in re.findall(r"(\d*)([a-z]*)", article)]


def _wording(row: ArticleVersion | None) -> str | None:
    """The comparable wording of the row; ``None`` when there is none."""
    if row is None or row.text is None:
        return None
    text = normalize(row.text)
    return None if text.rstrip(".") == REPEALED else wording_key(text)


@dataclass(frozen=True)
class _Day:
    row: ArticleVersion | None
    known: bool


def _on(history: Sequence[ArticleVersion], day: date) -> _Day:
    for position, row in enumerate(history):
        if row.valid_from <= day and (row.valid_to is None or day < row.valid_to):
            following = history[position + 1] if position + 1 < len(history) else None
            # As on the history of an article: an end with no known start after it is a guess.
            guessed = row.valid_to is not None and next_start(row, following) in (
                None,
                StartBasis.UNKNOWN,
            )
            return _Day(row, row.status is not Status.REVIEW and not guessed)
    first = history[0]
    # A later consolidated text records an article that it adds as absent from its own day.
    before = day < first.valid_from and first.text is None and first.status is not Status.REVIEW
    return _Day(None, before)


def _kind(before: _Day, after: _Day) -> ChangeKind | None:
    if not (before.known and after.known):
        return ChangeKind.UNCERTAIN
    old, new = _wording(before.row), _wording(after.row)
    if old == new:
        return None
    if old is None:
        return ChangeKind.ADDED
    if new is None:
        gone = after.row is None or after.row.text is None
        return ChangeKind.REMOVED if gone else ChangeKind.REPEALED
    return ChangeKind.CHANGED


def compare_dates(
    versions: Sequence[ArticleVersion], known_until: date, start: date, end: date
) -> Comparison:
    """The articles of one build whose wording on *start* and on *end* differs or is unknown.

    Raises ``NotCoveredError`` unless ``first day <= start < end <= known_until``.
    """
    first_day = min(v.valid_from for v in versions)
    if not first_day <= start < end <= known_until:
        raise NotCoveredError(first_day, known_until)
    articles: dict[str, list[ArticleVersion]] = {}
    for version in sorted(versions, key=lambda v: (v.position, v.valid_from)):
        articles.setdefault(version.article, []).append(version)
    changes: list[ArticleChange] = []
    unconfirmed = 0
    for article in sorted(articles, key=_order):
        before, after = (_on(articles[article], day) for day in (start, end))
        kind = _kind(before, after)
        if kind:
            changes.append(ArticleChange(article, kind, before.row, after.row))
        else:
            unconfirmed += any(
                day.row is not None and day.row.status is Status.UNVERIFIED
                for day in (before, after)
            )
    return Comparison(changes, unconfirmed)

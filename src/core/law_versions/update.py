"""Build the article versions of a law from its consolidated texts up to today.

Each pair of consolidated texts is replayed and compared, then the periods are joined.
From the newest text to today the amending acts are replayed with nothing to compare.
"""

from __future__ import annotations

import itertools
import logging
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date, timedelta
from typing import Any, Protocol

from core.law_keys import check_law_key
from core.law_versions.amendments import Operation, operations
from core.law_versions.build import (
    PRINTED_EARLY,
    ArticleVersion,
    StartBasis,
    Status,
    build_versions,
    join_reasons,
)
from core.law_versions.html import Unit, normalize
from core.law_versions.replay import (
    UNCHANGED,
    articles_of,
    places_of,
    replay,
    verify,
    wording_key,
)

__all__ = ["ActSource", "LawBuild", "build_law"]

_log = logging.getLogger(__name__)

# An act listed this long before the first text is old news, but for its late provisions.
_LOOK_AROUND = timedelta(days=400)
# Two periods that give the same wording: a doubt stays, else one check is enough.
_RANK = {Status.REVIEW: 0, Status.VERIFIED: 1, Status.UNVERIFIED: 2}


class ActSource(Protocol):
    """The Sejm ELI data of one act."""

    def meta(self, act: str) -> dict[str, Any]: ...

    def units(self, act: str) -> list[Unit]: ...


@dataclass(frozen=True)
class LawBuild:
    versions: list[ArticleVersion]
    known_until: date


@dataclass(frozen=True)
class _Amending:
    act: str
    listed: date | None  # the date the API gives for it
    published: date | None
    operations: list[Operation] | None  # None: the act has no HTML text


def _day(value: object) -> date | None:
    return date.fromisoformat(value) if isinstance(value, str) and value else None


def _checkpoints(source: ActSource, law: dict[str, Any], first: str) -> list[tuple[date, str]]:
    """Consolidated texts with HTML from *first* on, oldest first."""
    start = _day(source.meta(first).get("legalStatusDate"))
    if start is None:
        raise ValueError(f"{first} has no legal status date")
    found = {start: first}
    for ref in law.get("references", {}).get("Inf. o tekście jednolitym", []):
        meta = source.meta(ref["id"])
        day = _day(meta.get("legalStatusDate"))
        if meta.get("textHTML") and day and day > start:
            found[day] = ref["id"]
    return sorted(found.items())


def _amending(source: ActSource, law: dict[str, Any], start: date) -> list[_Amending]:
    found: list[_Amending] = []
    for ref in law.get("references", {}).get("Akty zmieniające", []):
        listed = _day(ref.get("date"))
        # An old act can still bring a provision into force late, so each one is read.
        old = listed is not None and listed < start - _LOOK_AROUND
        meta = source.meta(ref["id"])
        published = _day(meta.get("promulgation"))
        ops = None
        if meta.get("textHTML") and published:
            units = list(articles_of(source.units(ref["id"])).values())
            ops = [
                replace(op, source=f"{ref['id']} {op.source}")
                for op in operations(units, law["title"], published)
            ]
        if old:
            # Only what has a date inside the built time matters of an act this old.
            late = [op for op in ops or [] if op.effective and op.effective > start]
            if late:
                found.append(_Amending(ref["id"], listed, published, late))
            continue
        # No operation at all means that the parser did not recognize the amendment.
        found.append(_Amending(ref["id"], listed, published, ops or None))
    return found


def _same(one: str | None, other: str | None) -> bool:
    if one is None or other is None:
        return one is other
    return wording_key(normalize(one)) == wording_key(normalize(other))


def _join(
    earlier: list[ArticleVersion], later: list[ArticleVersion], at: date
) -> list[ArticleVersion]:
    """Join two periods of every article that meet on *at*."""
    rows: dict[str, list[ArticleVersion]] = {}
    for row in earlier:
        rows.setdefault(row.article, []).append(row)
    following: dict[str, list[ArticleVersion]] = {}
    for row in later:
        following.setdefault(row.article, []).append(row)
    for article, history in rows.items():
        last, after = history[-1], following.pop(article, [])
        # An article that an earlier join closed stays closed: it was not in that text.
        open_ = last.valid_to is None
        head = after[0] if after else None
        if head and open_ and _same(last.text, head.text):
            status = min(last.status, head.status, key=_RANK.__getitem__)
            doubt = join_reasons(last.doubt, head.doubt)
            history[-1] = replace(last, valid_to=head.valid_to, status=status, doubt=doubt)
            history.extend(after[1:])
            continue
        if open_ and last.valid_from >= at:  # it would be in force for no day at all
            history.pop()
            if last.status is Status.REVIEW:
                after = [
                    replace(row, status=Status.REVIEW, doubt=join_reasons(last.doubt, row.doubt))
                    for row in after
                ]
        elif open_:
            history[-1] = replace(last, valid_to=at)
        history.extend(after)
    rows.update(following)
    return [
        replace(row, position=position)
        for history in rows.values()
        for position, row in enumerate(history)
    ]


def _dated(rows: list[ArticleVersion], listed: dict[str, date]) -> list[ArticleVersion]:
    """Mark a start date that the API gives for the amending act too."""
    return [
        replace(row, start_basis=StartBasis.CHECKED)
        if row.start_basis is StartBasis.PARSED
        and listed.get(row.source.partition(" ")[0]) == row.valid_from
        else row
        for row in rows
    ]


def _known_until(acts: Sequence[_Amending], after: date, today: date) -> date:
    """The day before the first change after the newest text that cannot be placed."""
    gaps: list[date] = []
    for act in acts:
        if act.operations is None:
            day = act.listed or act.published
        elif any(op.effective is None or not op.article for op in act.operations):
            day = act.published
        else:
            continue
        if day is None:
            raise ValueError(f"{act.act} has no date at all")
        if day > after:
            gaps.append(day - timedelta(days=1))
    return max(after, min([today, *gaps]))


@dataclass(frozen=True)
class _Text:
    """A consolidated text: the day it states the law for, and what it prints."""

    day: date
    act: str
    articles: dict[str, Unit]
    places: dict[str, str]


def _read(source: ActSource, day: date, act: str) -> _Text:
    units = source.units(act)
    return _Text(day, act, articles_of(units), places_of(units))


def _printed_in(row: ArticleVersion, number: str, texts: Sequence[_Text]) -> str:
    """The newest text of the interval of *row* that prints its wording."""
    for text in reversed(texts):
        unit = text.articles.get(number)
        inside = row.valid_from <= text.day and (row.valid_to is None or text.day < row.valid_to)
        if inside and unit and row.text is not None and _same(row.text, unit.full_text()):
            return text.act
    return ""


def _numbers(place: str) -> list[str]:
    """``Tytuł IV: Czynności prawne / Dział IV`` to the numbers, without the names."""
    return [level.partition(":")[0] for level in place.split(" / ")]


def _place(row: ArticleVersion, number: str, texts: Sequence[_Text]) -> str:
    """The headings above the article while the wording was in force.

    Each consolidated text of the interval counts, and one that moved the article to other
    numbers is named by its day. With no text inside, the newest earlier one counts, else
    the oldest. Of texts with the same numbers, the newest with the most names is shown.
    """
    having = [text for text in texts if number in text.places]
    ended = row.valid_to
    before = [t for t in having if ended is None or t.day < ended]
    inside = [t for t in before if t.day >= row.valid_from]
    runs = itertools.groupby(
        inside or before[-1:] or having[:1], key=lambda t: _numbers(t.places[number])
    )
    parts: list[str] = []
    for _, run in runs:
        printed = list(run)
        place = max(reversed(printed), key=lambda t: t.places[number].count(":")).places[number]
        parts.append(f"in the text of {printed[0].day}: {place}" if parts else place)
    return "; ".join(filter(None, parts))


def _described(rows: list[ArticleVersion], title: str, texts: list[_Text]) -> list[ArticleVersion]:
    """Add the name of the law, the place of each article and the text that prints it."""
    described: list[ArticleVersion] = []
    for row in rows:
        number = row.article.replace("^", "_")
        described.append(
            replace(
                row,
                law_title=title,
                location=_place(row, number, texts),
                printed_in=_printed_in(row, number, texts),
            )
        )
    return described


def build_law(source: ActSource, law_id: str, first: str, today: date) -> LawBuild:
    """Every article of *law_id* from the consolidated text *first* to *today*."""
    check_law_key(law_id)
    law = source.meta(law_id)
    checkpoints = _checkpoints(source, law, first)
    start = checkpoints[0][0]
    acts = _amending(source, law, start)
    ops = [op for act in acts for op in act.operations or []]
    rows: list[ArticleVersion] = []
    texts = [_read(source, *checkpoints[0])]
    base = texts[0].articles
    for (after, _), (until, act) in itertools.pairwise(checkpoints):
        texts.append(_read(source, until, act))
        checkpoint = texts[-1].articles
        result = replay(base, ops, after, until)
        ahead = replay(result.articles, ops, until, date.max)
        differing = verify(result.articles, checkpoint, ahead.articles)
        printed = [op.article for op, why in ahead.failed if why == UNCHANGED]
        # The next text can print a later wording instead of the one in force.
        unprinted = verify(result.articles, checkpoint)
        period = build_versions(law_id, result, after, differing, unprinted, printed)
        rows = _join(rows, period, after) if rows else period
        _log.info("law period built: law=%s until=%s differing=%d", law_id, until, len(differing))
        base = checkpoint
    newest = texts[-1].day
    known_until = _known_until(acts, newest, today)
    result = replay(base, ops, newest, known_until)
    ahead = replay(result.articles, ops, known_until, date.max)
    # A replacement the newest text already prints: its wording before the date is not known.
    printed = {op.article.replace("_", "^") for op, why in ahead.failed if why == UNCHANGED}
    tail = [
        replace(row, status=Status.REVIEW, doubt=join_reasons(row.doubt, PRINTED_EARLY))
        if row.article in printed
        else row
        for row in build_versions(law_id, result, newest, None)
    ]
    rows = _join(rows, tail, newest) if rows else tail
    rows = _dated(rows, {a.act: a.listed for a in acts if a.listed})
    title = str(law["title"]).strip().rstrip(".")
    return LawBuild(_described(rows, title, texts), known_until)

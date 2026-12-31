"""What differs between two days of one law, and what cannot be told."""

from __future__ import annotations

from datetime import date

import pytest

from core.law_versions.build import ArticleVersion, StartBasis, Status
from core.law_versions.compare import ChangeKind, NotCoveredError, compare_dates

SINCE, MID, UNTIL = date(2020, 1, 1), date(2022, 1, 1), date(2024, 1, 1)
START, END = date(2021, 1, 1), date(2023, 1, 1)


def _row(
    text: str | None,
    start: date = SINCE,
    end: date | None = None,
    status: Status = Status.VERIFIED,
    article: str = "1",
    basis: StartBasis = StartBasis.PARSED,
    position: int = 0,
) -> ArticleVersion:
    return ArticleVersion(article, position, start, end, text, status, "", basis)


def _two(before: str | None, after: str | None, **kw: object) -> list[ArticleVersion]:
    return [_row(before, end=MID), _row(after, start=MID, position=1, **kw)]  # type: ignore[arg-type]


def _kinds(versions: list[ArticleVersion]) -> list[ChangeKind]:
    return [c.kind for c in compare_dates(versions, UNTIL, START, END).changes]


@pytest.mark.parametrize(
    ("before", "after", "kind"),
    [
        ("old", "new", ChangeKind.CHANGED),
        (None, "new", ChangeKind.ADDED),
        ("(uchylony)", "new", ChangeKind.ADDED),
        ("old", "(uchylony)", ChangeKind.REPEALED),
    ],
)
def test_names_a_certain_difference(before: str | None, after: str, kind: ChangeKind) -> None:
    assert _kinds(_two(before, after)) == [kind]


def test_a_text_that_a_later_printing_lacks_is_not_called_repealed() -> None:
    rows = _two("old", None)
    assert _kinds(rows) == [ChangeKind.REMOVED]
    # The same with an unknown start: the end of the old wording is not known either.
    rows = _two("old", None, basis=StartBasis.UNKNOWN)
    assert _kinds(rows) == [ChangeKind.UNCERTAIN]


@pytest.mark.parametrize(
    ("before", "after"),
    [("a „b” \u2013 c", 'a "b" - c'), (None, "(uchylony)"), ("(uchylony)", None), ("x", "x")],
)
def test_no_change(before: str | None, after: str | None) -> None:
    assert _kinds(_two(before, after)) == []


def test_open_rows_are_certain() -> None:
    assert _kinds([_row("x")]) == []


@pytest.mark.parametrize("status_on", [0, 1])
def test_a_review_wording_cannot_be_told(status_on: int) -> None:
    rows = _two("x", "x")
    old = rows[status_on]
    rows[status_on] = ArticleVersion(
        old.article, old.position, old.valid_from, old.valid_to, old.text, Status.REVIEW
    )
    assert _kinds(rows) == [ChangeKind.UNCERTAIN]


def test_an_unknown_date_of_change_cannot_be_told() -> None:
    assert _kinds(_two("old", "new", basis=StartBasis.UNKNOWN)) == [ChangeKind.UNCERTAIN]


def test_an_article_recorded_by_a_later_text_was_added() -> None:
    rows = [_row(None, start=MID, end=date(2022, 6, 1)), _row("new", start=date(2022, 6, 1))]
    assert _kinds([*rows, _row("y", article="9")]) == [ChangeKind.ADDED]


def test_an_article_recorded_after_both_days_is_not_listed() -> None:
    later = date(2023, 6, 1)
    rows = [_row("x", article="1"), _row(None, start=later, article="2")]
    assert _kinds(rows) == []


@pytest.mark.parametrize(
    "rows",
    [
        [_row("new", start=MID)],  # first seen with a text: what was before is not known
        [_row(None, start=MID, status=Status.REVIEW)],
        [_row("x", end=MID)],  # ends and nothing follows
        [_row("x", end=date(2020, 6, 1)), _row(None, start=MID)],  # a gap before a later row
    ],
)
def test_a_missing_row_cannot_be_told(rows: list[ArticleVersion]) -> None:
    other = _row("y", article="9")
    assert _kinds([*rows, other]) == [ChangeKind.UNCERTAIN]


def test_counts_unlisted_articles_on_unconfirmed_wording() -> None:
    rows = [_row("x", status=Status.UNVERIFIED), _row("y", article="2")]
    assert compare_dates(rows, UNTIL, START, END).unconfirmed == 1


def test_orders_articles_by_number() -> None:
    rows = [
        r
        for number in ("10", "2", "2^1")
        for r in (
            _row("old", end=MID, article=number),
            _row("new", start=MID, article=number, position=1),
        )
    ]
    changes = compare_dates(rows, UNTIL, START, END).changes
    assert [c.article for c in changes] == ["2", "2^1", "10"]


@pytest.mark.parametrize(
    ("start", "end"),
    [
        (date(2019, 12, 31), END),
        (START, date(2024, 1, 2)),
        (END, START),
        (START, START),
    ],
)
def test_refuses_days_outside_the_history(start: date, end: date) -> None:
    with pytest.raises(NotCoveredError) as refused:
        compare_dates([_row("x")], UNTIL, start, end)
    assert (refused.value.first_day, refused.value.known_until) == (SINCE, UNTIL)

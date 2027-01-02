"""Rows of a comparison: line alignment, words inside a changed line, unified diff input."""

from __future__ import annotations

import time

import pytest

from core.textdiff import ADDED, REMOVED, SAME, Row, compare_lines, from_unified


def _ops(row: Row) -> list[tuple[str, str]]:
    return list(row.ops)


def test_equal_lines_are_unchanged() -> None:
    rows = compare_lines(["a", "b"], ["a", "b"])

    assert [_ops(r) for r in rows] == [[(SAME, "a")], [(SAME, "b")]]
    assert not any(r.changed for r in rows)


def test_a_changed_line_marks_only_the_changed_words() -> None:
    (row,) = compare_lines(["the term is ten years."], ["the term is six years."])

    assert _ops(row) == [
        (SAME, "the term is "),
        (REMOVED, "ten"),
        (ADDED, "six"),
        (SAME, " years."),
    ]


def test_a_changed_phrase_is_one_removal_and_one_addition() -> None:
    (row,) = compare_lines(["pay the old small fee now"], ["pay the new high fee now"])

    assert _ops(row) == [
        (SAME, "pay the "),
        (REMOVED, "old small"),
        (ADDED, "new high"),
        (SAME, " fee now"),
    ]


def test_a_changed_point_keeps_its_partner_when_a_point_is_added() -> None:
    old = ["pkt 3: hid a will."]
    new = ["pkt 3: hid a will;", "pkt 4: did not pay maintenance;"]

    first, second = compare_lines(old, new)

    assert _ops(first) == [(SAME, "pkt 3: hid a will"), (REMOVED, "."), (ADDED, ";")]
    assert _ops(second) == [(ADDED, "pkt 4: did not pay maintenance;")]


def test_unlike_lines_are_removed_and_added() -> None:
    rows = compare_lines(["alpha beta gamma"], ["one two three"])

    assert [_ops(r) for r in rows] == [
        [(REMOVED, "alpha beta gamma")],
        [(ADDED, "one two three")],
    ]


def test_a_very_long_changed_line_has_no_word_comparison() -> None:
    old = "word " * 5000
    new = old + "end"

    rows = compare_lines([old], [new])

    assert [_ops(r) for r in rows] == [[(REMOVED, old)], [(ADDED, new)]]


@pytest.mark.parametrize(("old", "new", "kind"), [([], ["x"], ADDED), (["x"], [], REMOVED)])
def test_one_empty_side(old: list[str], new: list[str], kind: str) -> None:
    assert [_ops(r) for r in compare_lines(old, new)] == [[(kind, "x")]]


def test_unified_diff_gives_one_group_per_hunk_and_skips_the_file_header() -> None:
    diff = (
        "--- revision 1\n+++ revision 2\n@@ -1,2 +1,2 @@\n title: A\n-text: old\n+text: new\n"
        "\\ No newline at end of file\n@@ -9 +9,2 @@\n--- dash line\n+++ plus line"
    )

    first, second = from_unified(diff)

    assert _ops(first[0]) == [(SAME, "title: A")]
    assert _ops(first[1]) == [(SAME, "text: "), (REMOVED, "old"), (ADDED, "new")]
    # Inside a hunk the first character alone says the kind of the line.
    assert "".join(t for row in second for k, t in row.ops if k == REMOVED).startswith("-")
    assert "".join(t for row in second for k, t in row.ops if k == ADDED).startswith("+")


def test_no_hunks_gives_no_groups() -> None:
    assert from_unified("") == []


@pytest.mark.parametrize(
    ("old", "new"),
    [
        (["a b " * 700] * 9, ["a c " * 700] * 9),
        (["0,00 " * 300], ["0,00 1,00 " * 150]),
        ([" ".join(f"w{n % 700}" for n in range(1400))] * 40, ["w1 w2 " * 700] * 40),
    ],
    ids=["repeated-words", "table-row", "many-long-lines"],
)
def test_repetitive_text_is_compared_quickly(old: list[str], new: list[str]) -> None:
    started = time.perf_counter()

    rows = compare_lines(old, new)

    # Seconds to hours without a work limit; the margin is for a loaded machine.
    assert time.perf_counter() - started < 5
    assert "".join(t for r in rows for k, t in r.ops if k != ADDED) == "".join(old)
    assert "".join(t for r in rows for k, t in r.ops if k != REMOVED) == "".join(new)


def test_a_long_paragraph_still_has_word_marks() -> None:
    old = " ".join(f"word{n}," if n % 12 == 0 else f"word{n}" for n in range(400))

    (row,) = compare_lines([old], [old.replace("word200", "other")])

    assert (REMOVED, "word200") in row.ops
    assert (ADDED, "other") in row.ops


def test_a_very_long_repetitive_article_is_aligned_quickly() -> None:
    old = ["| - | - |"] * 8000 + ["end"]
    new = ["| - | - |"] * 8000 + ["new end"]
    started = time.perf_counter()

    rows = compare_lines(old, new)

    assert time.perf_counter() - started < 5
    assert ["".join(t for k, t in r.ops if k != ADDED) for r in rows if r.changed][-1] == "end"
    assert "".join(t for r in rows for k, t in r.ops if k != REMOVED) == "".join(new)

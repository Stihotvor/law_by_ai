"""HTML of a comparison: marks, folding of unchanged parts, side by side and escaping."""

from __future__ import annotations

import pytest

from core.textdiff import compare_lines, from_unified
from ui.components.comparison import comparison_html

LAW_OLD = [
    "§ 1: An heir may be unworthy if he:",
    "pkt 1: did a crime;",
    "pkt 2: used a threat;",
    "pkt 3: hid a will.",
    "§ 2: The testator may forgive.",
]
LAW_NEW = [*LAW_OLD[:3], "pkt 3: hid a will;", "pkt 4: did not pay;", LAW_OLD[4]]


def _law(*, side_by_side: bool = False) -> str:
    return comparison_html(
        [compare_lines(LAW_OLD, LAW_NEW)],
        labels=("Before", "After"),
        fold=True,
        side_by_side=side_by_side,
    )


def test_changes_are_marked_inside_the_text() -> None:
    html = _law()

    assert "<del>.</del><ins>;</ins>" in html
    assert "<ins><b>pkt 4:</b> did not pay;</ins>" in html
    assert "Red struck text was removed. Green underlined text was added." in html


def test_unchanged_parts_are_folded_and_the_lead_in_stays_visible() -> None:
    html = _law()

    assert "<summary>2 points unchanged</summary>" in html
    assert "<summary>§ 2 unchanged</summary>" in html
    before_fold = html.split("<details>")[0]
    assert "<b>§ 1:</b> An heir may be unworthy" in before_fold


def test_other_unchanged_runs_are_counted_as_parts() -> None:
    old = ["one", "two", "three"]
    html = comparison_html(
        [compare_lines(old, [*old, "four"])], labels=("a", "b"), fold=True, side_by_side=False
    )

    assert "<summary>3 parts unchanged</summary>" in html


def test_side_by_side_puts_each_wording_in_its_column() -> None:
    html = _law(side_by_side=True)

    assert "<div>Before</div><div>After</div>" in html
    assert "<del>.</del>" in html
    assert "<ins>;</ins>" in html
    assert "<del>.</del><ins>" not in html
    # The added point has an empty cell on the old side.
    assert "<div></div><div><ins><b>pkt 4:</b> did not pay;</ins></div>" in html


def test_parts_of_a_unified_diff_have_a_note_between_them() -> None:
    groups = from_unified("@@ -1 +1 @@\n-a\n+b\n@@ -9 +9 @@\n-c\n+d")

    html = comparison_html(groups, labels=("v1", "v2"), fold=False, side_by_side=False)

    assert html.count("Unchanged text not shown") == 1
    assert "<details>" not in html


def test_text_and_labels_are_never_markup() -> None:
    markup = '<script>alert("x")</script>'
    for side in (False, True):
        html = comparison_html(
            [compare_lines(["<b>&", markup], ["<b>&", "<img src=x>"])],
            labels=("<i>", "</style>"),
            fold=True,
            side_by_side=side,
        )

        assert "<script" not in html
        assert "<img" not in html
        assert "<i>" not in html
        assert html.count("</style>") == 1


def test_a_paragraph_with_a_changed_point_is_not_called_unchanged() -> None:
    # The lead-in does not end with a colon.
    old = ["§ 1: The taxpayer files a return in which", "pkt 1: a", "pkt 2: b"]
    html = comparison_html(
        [compare_lines(old, old[:2])], labels=("a", "b"), fold=True, side_by_side=False
    )

    assert "§ 1 unchanged" not in html
    assert "<summary>1 point unchanged</summary>" in html
    assert "<b>§ 1:</b> The taxpayer" in html.split("<details>")[0]


_BEFORE_REWRITE = [
    "§ 1: Wniosek zawiera:",
    "pkt 1: imię i nazwisko;",
    "§ 2: Organ wydaje decyzję w terminie miesiąca.",
]
_AFTER_REWRITE = [
    *_BEFORE_REWRITE[:2],
    "pkt 2: numer telefonu;",
    "§ 2: Minister określi, w drodze rozporządzenia, wzór formularza oraz sposób jego składania.",
]


@pytest.mark.parametrize(
    ("old", "new", "folded"),
    [
        (_BEFORE_REWRITE, _AFTER_REWRITE, "1 point unchanged"),
        (_AFTER_REWRITE, _BEFORE_REWRITE, "1 point unchanged"),
    ],
    ids=["point-added", "point-removed"],
)
def test_a_point_after_a_rewritten_paragraph_still_counts(
    old: list[str], new: list[str], folded: str
) -> None:
    for side in (False, True):
        html = comparison_html(
            [compare_lines(old, new)], labels=("a", "b"), fold=True, side_by_side=side
        )

        assert "§ 1 unchanged" not in html
        assert "<b>§ 1:</b> Wniosek" in html.split("<details>")[0]
        assert f"<summary>{folded}</summary>" in html

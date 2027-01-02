"""Changes shown inside the text, with a switch to side by side (design book, decision 5).

The texts come from laws, documents and procedure uploads, so every piece is escaped and
nothing in them is markup.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from html import escape

import streamlit as st

from core.textdiff import ADDED, REMOVED, Row

__all__ = ["comparison_html", "show_comparison"]

_LEGEND = "Red struck text was removed. Green underlined text was added."
_SKIPPED = "Unchanged text not shown"
_MARKS = {REMOVED: "del", ADDED: "ins"}
# The label of a unit as core.law_versions writes it at the start of a line.
_LABEL = re.compile(r"(?:§|ust\.|pkt|lit\.) [^:]{1,12}:")
_LEVELS = {"§": 1, "ust.": 1, "pkt": 2, "lit.": 3}
# Text keeps the colour of the theme, also in a dialog; the marks are half transparent.
_STYLE = (
    "<style>"
    ".lbai-diff{white-space:pre-wrap;overflow-wrap:anywhere}"
    ".lbai-diff .row,.lbai-diff .head{padding:6px 0;border-bottom:1px solid rgba(128,128,128,.25)}"
    ".lbai-diff .side{display:grid;grid-template-columns:1fr 1fr;column-gap:24px}"
    ".lbai-diff .head{font-weight:600}"
    ".lbai-diff .note,.lbai-diff summary{opacity:.7;padding:6px 0}"
    ".lbai-diff summary{cursor:pointer;min-height:44px}"
    ".lbai-diff del{background:rgba(214,48,49,.18);text-decoration:line-through #d63031}"
    ".lbai-diff ins{background:rgba(46,160,67,.22);text-decoration:underline #2ea043}"
    "</style>"
)


def _line(row: Row) -> str:
    return "".join(text for _, text in row.ops)


def _marked(ops: Sequence[tuple[str, str]]) -> str:
    """The pieces of one line; the label of a unit is bold."""
    line = "".join(text for _, text in ops)
    match = _LABEL.match(line)
    bold = match.end() if match else 0
    out: list[str] = []
    for kind, text in ops:
        head, text = text[:bold], text[bold:]
        bold -= len(head)
        inner = (f"<b>{escape(head)}</b>" if head else "") + escape(text)
        mark = _MARKS.get(kind)
        out.append(f"<{mark}>{inner}</{mark}>" if mark else inner)
    return "".join(out)


def _row(row: Row, side_by_side: bool) -> str:
    if not side_by_side:
        return f'<div class="row">{_marked(row.ops)}</div>'
    old = [(kind, text) for kind, text in row.ops if kind != ADDED]
    new = [(kind, text) for kind, text in row.ops if kind != REMOVED]
    return f'<div class="row side"><div>{_marked(old)}</div><div>{_marked(new)}</div></div>'


def _level(line: str) -> int:
    match = _LABEL.match(line)
    return _LEVELS[line.split(" ", 1)[0]] if match else 0


def _lead_ins(run: Sequence[Row], following: Row) -> set[int]:
    """Places in *run* of the lines that introduce the changed line *following*."""
    level = _level(_line(following))
    kept: set[int] = set()
    for at in range(len(run) - 1, -1, -1):
        line = _line(run[at])
        # Also without a colon: a higher unit before a changed point is its parent.
        if level > 1 and 0 < _level(line) < level:
            kept.add(at)
            level = _level(line)
    return kept


def _lead_ins_of_sides(run: Sequence[Row], after: Sequence[Row]) -> set[int]:
    """The lead-ins of the first line of each side after *run*.

    A rewritten next paragraph can come before an added point, so each side is read alone.
    """
    kept: set[int] = set()
    for other in (ADDED, REMOVED):
        for row in after:
            ops = tuple((kind, text) for kind, text in row.ops if kind != other)
            if ops:
                kept |= _lead_ins(run, Row(ops))
                break
    return kept


def _starts_paragraph(rows: Sequence[Row], other: str) -> bool:
    """Whether the next line of the side without *other* pieces starts a paragraph, if any.

    Each side is read alone: a rewritten next paragraph can come before an added point.
    """
    for row in rows:
        texts = [text for kind, text in row.ops if kind != other]
        if texts:
            return _level("".join(texts)) == 1
    return True


def _folded_label(run: Sequence[Row], after: Sequence[Row]) -> str:
    lines = [_line(row) for row in run]
    levels = [_level(line) for line in lines]
    # A whole paragraph only when the next line is not a part of it.
    ends = _starts_paragraph(after, ADDED) and _starts_paragraph(after, REMOVED)
    if ends and levels[0] == 1 and all(level > 1 for level in levels[1:]):
        return f"{lines[0].partition(':')[0]} unchanged"
    noun = "point" if all(level == 2 for level in levels) else "part"
    return f"{len(run)} {noun}{'' if len(run) == 1 else 's'} unchanged"


def _folded(rows: Sequence[Row], side_by_side: bool) -> str:
    out: list[str] = []
    run: list[Row] = []

    def close(kept: set[int], end: int) -> None:
        """Write the unchanged *run*, which ends before ``rows[end]``."""
        start = end - len(run)
        part: list[Row] = []
        for at, row in enumerate([*run, None]):
            if row is not None and at not in kept:
                part.append(row)
                continue
            if part:
                body = "".join(_row(r, side_by_side) for r in part)
                label = escape(_folded_label(part, rows[start + at :]))
                out.append(f"<details><summary>{label}</summary>{body}</details>")
                part = []
            if row is not None:
                out.append(_row(row, side_by_side))
        run.clear()

    for index, row in enumerate(rows):
        if not row.changed:
            run.append(row)
            continue
        close(_lead_ins_of_sides(run, rows[index:]), index)
        out.append(_row(row, side_by_side))
    close(set(), len(rows))
    return "".join(out)


def comparison_html(
    groups: Sequence[Sequence[Row]],
    *,
    labels: tuple[str, str],
    fold: bool,
    side_by_side: bool,
) -> str:
    """*groups* are parts of the text with unchanged text left out between them."""
    parts = [
        _folded(rows, side_by_side) if fold else "".join(_row(r, side_by_side) for r in rows)
        for rows in groups
    ]
    head = f'<div class="note">{_LEGEND}</div>'
    if side_by_side:
        old, new = (escape(label) for label in labels)
        head += f'<div class="head side"><div>{old}</div><div>{new}</div></div>'
    body = f'<div class="note">{_SKIPPED}</div>'.join(parts)
    return f'{_STYLE}<div class="lbai-diff">{head}{body}</div>'


def show_comparison(
    groups: Sequence[Sequence[Row]], *, labels: tuple[str, str], key: str, fold: bool = False
) -> None:
    """The switch and the comparison; *labels* name the two sides."""
    side_by_side = st.toggle("Side by side", key=key)
    st.html(comparison_html(groups, labels=labels, fold=fold, side_by_side=side_by_side))

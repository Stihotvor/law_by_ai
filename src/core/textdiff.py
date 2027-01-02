"""Where two texts differ: lines first, then the words inside a changed line. Pure."""

from __future__ import annotations

import difflib
import re
from collections.abc import Sequence
from dataclasses import dataclass

__all__ = ["ADDED", "REMOVED", "SAME", "Row", "compare_lines", "from_unified"]

SAME, REMOVED, ADDED = "same", "removed", "added"

_TOKENS = re.compile(r"\w+|\s+|[^\w\s]")
# The word comparison grows with the square of the length, so a longer line is not compared.
_MAX_TOKENS = 3000
# A changed line looks this far for its partner, so a large rewrite stays fast.
_LOOK_AHEAD = 20
# Share of equal words from which two lines count as one line that changed.
_ALIKE = 0.4


@dataclass(frozen=True)
class Row:
    """One line of the comparison as ``(SAME | REMOVED | ADDED, text)`` pieces."""

    ops: tuple[tuple[str, str], ...]

    @property
    def changed(self) -> bool:
        return any(kind != SAME for kind, _ in self.ops)


def _words(old: list[str], new: list[str]) -> Row:
    """The word comparison of two alike lines.

    A space or a sign that stays between two changes goes with them, so that a changed
    phrase reads as one removal and one addition.
    """
    codes = difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes()
    ops: list[tuple[str, str]] = []
    removed, added = "", ""

    def flush() -> None:
        ops.extend((kind, text) for kind, text in ((REMOVED, removed), (ADDED, added)) if text)

    for at, (tag, i1, i2, j1, j2) in enumerate(codes):
        before, after = "".join(old[i1:i2]), "".join(new[j1:j2])
        between = 0 < at < len(codes) - 1 and not any(c.isalnum() for c in before)
        if tag != "equal" or between:
            removed, added = removed + before, added + after
            continue
        flush()
        removed, added = "", ""
        ops.append((SAME, before))
    flush()
    return Row(tuple(ops))


def _alike(old: list[str], new: list[str]) -> bool:
    matcher = difflib.SequenceMatcher(
        None,
        [t for t in old if not t.isspace()],
        [t for t in new if not t.isspace()],
        autojunk=False,
    )
    return matcher.quick_ratio() >= _ALIKE and matcher.ratio() >= _ALIKE


def _pair(old: Sequence[str], new: Sequence[str]) -> list[Row]:
    """Rows of one replaced block; the order of both sides is kept."""
    rows: list[Row] = []
    new_tokens = [_TOKENS.findall(line) for line in new]
    at = 0
    for line in old:
        tokens = _TOKENS.findall(line)
        partner = None
        if len(tokens) <= _MAX_TOKENS:
            partner = next(
                (
                    k
                    for k in range(at, min(at + _LOOK_AHEAD, len(new)))
                    if len(new_tokens[k]) <= _MAX_TOKENS and _alike(tokens, new_tokens[k])
                ),
                None,
            )
        if partner is None:
            rows.append(Row(((REMOVED, line),)))
            continue
        rows += [Row(((ADDED, added),)) for added in new[at:partner]]
        rows.append(_words(tokens, new_tokens[partner]))
        at = partner + 1
    rows += [Row(((ADDED, added),)) for added in new[at:]]
    return rows


def compare_lines(old: Sequence[str], new: Sequence[str]) -> list[Row]:
    """All lines of both texts, in order."""
    rows: list[Row] = []
    matcher = difflib.SequenceMatcher(None, old, new, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            rows += [Row(((SAME, line),)) for line in old[i1:i2]]
        else:
            rows += _pair(old[i1:i2], new[j1:j2])
    return rows


def from_unified(diff: str) -> list[list[Row]]:
    """The rows of each hunk of a unified diff; lines before the first hunk are skipped."""
    groups: list[list[Row]] = []
    removed: list[str] = []
    added: list[str] = []

    def flush() -> None:
        if removed or added:
            groups[-1].extend(_pair(removed, added))
            removed.clear()
            added.clear()

    for line in diff.split("\n"):
        if line.startswith("@@"):
            if groups:
                flush()
            groups.append([])
        elif not groups:
            continue
        elif line.startswith("-"):
            if added:
                flush()
            removed.append(line[1:])
        elif line.startswith("+"):
            added.append(line[1:])
        elif line.startswith(" "):
            flush()
            groups[-1].append(Row(((SAME, line[1:]),)))
    if groups:
        flush()
    return groups

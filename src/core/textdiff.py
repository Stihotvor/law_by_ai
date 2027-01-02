"""Where two texts differ: lines first, then the words inside a changed line. Pure."""

from __future__ import annotations

import difflib
import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

__all__ = ["ADDED", "REMOVED", "SAME", "Row", "compare_lines", "from_unified"]

SAME, REMOVED, ADDED = "same", "removed", "added"

_TOKENS = re.compile(r"\w+|\s+|[^\w\s]")
# The word comparison can grow with more than the square of the equal words, which a table row
# or a fetched page can hold. Its cost is the number of equal token pairs: a line pair above the
# first limit, or after the second one is used up, is shown as removed and added.
_PAIR_COST = 20_000
_TOTAL_COST = 200_000
# A changed line looks this far for its partner, so a large rewrite stays fast.
_LOOK_AHEAD = 20
# Longer than this, lines that repeat often are no anchors for the line alignment.
_MAX_EXACT_LINES = 1000
# Share of equal words from which two lines count as one line that changed.
_ALIKE = 0.4


@dataclass(frozen=True)
class Row:
    """One line of the comparison as ``(SAME | REMOVED | ADDED, text)`` pieces."""

    ops: tuple[tuple[str, str], ...]

    @property
    def changed(self) -> bool:
        return any(kind != SAME for kind, _ in self.ops)


def _matcher(old: list[str], new: list[str]) -> difflib.SequenceMatcher[str]:
    # Spaces are no anchors: they are the most frequent token and would carry most of the cost.
    return difflib.SequenceMatcher(str.isspace, old, new, autojunk=False)


class _Budget:
    """The work that one call may still spend on word comparisons."""

    def __init__(self) -> None:
        self.left = _TOTAL_COST

    def spend(self, old: list[str], new: list[str]) -> bool:
        counts = Counter(new)
        cost = sum(n * counts[t] for t, n in Counter(old).items() if not t.isspace())
        if cost > min(_PAIR_COST, self.left):
            return False
        self.left -= cost
        return True


def _words(old: list[str], new: list[str]) -> Row:
    """The word comparison of two alike lines.

    A space or a sign that stays between two changes goes with them, so that a changed
    phrase reads as one removal and one addition.
    """
    codes = _matcher(old, new).get_opcodes()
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


def _alike(old: list[str], new: list[str], budget: _Budget) -> bool:
    matcher = _matcher(old, new)
    if matcher.quick_ratio() < _ALIKE or not budget.spend(old, new):
        return False
    return matcher.ratio() >= _ALIKE


def _pair(old: Sequence[str], new: Sequence[str], budget: _Budget) -> list[Row]:
    """Rows of one replaced block; the order of both sides is kept."""
    rows: list[Row] = []
    new_tokens = [_TOKENS.findall(line) for line in new]
    at = 0
    for line in old:
        tokens = _TOKENS.findall(line)
        partner = next(
            (
                k
                for k in range(at, min(at + _LOOK_AHEAD, len(new)))
                if _alike(tokens, new_tokens[k], budget)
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
    budget = _Budget()
    # Many repeated lines make matching grow with their square; a very long article skips them.
    matcher = difflib.SequenceMatcher(None, old, new, autojunk=len(new) > _MAX_EXACT_LINES)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            rows += [Row(((SAME, line),)) for line in old[i1:i2]]
        else:
            rows += _pair(old[i1:i2], new[j1:j2], budget)
    return rows


def from_unified(diff: str) -> list[list[Row]]:
    """The rows of each hunk of a unified diff; lines before the first hunk are skipped."""
    groups: list[list[Row]] = []
    removed: list[str] = []
    added: list[str] = []
    budget = _Budget()

    def flush() -> None:
        if removed or added:
            groups[-1].extend(_pair(removed, added, budget))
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

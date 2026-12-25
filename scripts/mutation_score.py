"""Fail when the mutmut killed percentage of a scope entry is below ``MIN_KILLED_PERCENT``.

The scope is ``[tool.mutmut] source_paths`` in ``pyproject.toml``. Each entry must reach
the threshold alone: a small module would disappear in one score over all entries.

Reads the ``*.meta`` files mutmut writes under ``mutants/``. A mutant counts as
killed only when mutmut 3.10.0 records the status ``killed`` for it (exit codes 1
and 3, see ``mutmut.stats.status_by_exit_code``). Timeouts, segfaults, type-check
catches, survivors (0), no-tests (5, 33), skipped, suspicious, interrupted,
unchecked (None) and unknown codes stay in the total but do not count as killed.

Usage: python scripts/mutation_score.py [mutants_dir [pyproject]]
"""

import json
import sys
import tomllib
from pathlib import Path

# The only place the mutation threshold lives. Raise it, never lower it.
MIN_KILLED_PERCENT = 97


# Exit codes mutmut 3.10.0 maps to the status "killed".
KILLED_CODES = frozenset({1, 3})


def count(path: Path) -> tuple[int, int]:
    """Return ``(killed, total)`` over the meta files of *path*, a folder or one source file."""
    single = path.with_name(f"{path.name}.meta")
    metas = [single] if single.is_file() else sorted(path.rglob("*.meta"))
    killed = total = 0
    for meta in metas:
        codes = json.loads(meta.read_text(encoding="utf-8"))["exit_code_by_key"]
        for code in codes.values():
            total += 1
            killed += code in KILLED_CODES
    return killed, total


def percent(killed: int, total: int) -> float:
    return 100.0 * killed / total if total else 0.0


def scope(pyproject: Path) -> list[str]:
    """Return the scope entries mutmut mutates."""
    data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
    return list(data["tool"]["mutmut"]["source_paths"])


def check(mutants_dir: Path, entry: str) -> bool:
    """Print the score of one scope entry; return True when it reaches the threshold."""
    killed, total = count(mutants_dir / entry)
    if total == 0:
        print(f"FAIL {entry}: no mutants found under {mutants_dir}")
        return False
    score = percent(killed, total)
    ok = score >= MIN_KILLED_PERCENT
    print(
        f"{'PASS' if ok else 'FAIL'} {entry}: {killed}/{total} killed = {score:.2f}% "
        f"(minimum {MIN_KILLED_PERCENT}%)"
    )
    return ok


def main(argv: list[str]) -> int:
    mutants_dir = Path(argv[1]) if len(argv) > 1 else Path("mutants")
    pyproject = Path(argv[2]) if len(argv) > 2 else Path("pyproject.toml")
    entries = scope(pyproject)
    if not entries:
        print(f"no mutation scope in {pyproject}")
        return 1
    results = [check(mutants_dir, entry) for entry in entries]
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))

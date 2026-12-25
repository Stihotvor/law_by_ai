"""Tests for the mutation score gate script."""

import importlib.util
import json
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "mutation_score.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("mutation_score", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _write(root: Path, codes: dict[str, int | None]) -> None:
    (root / "pkg").mkdir(parents=True, exist_ok=True)
    (root / "pkg" / "m.py.meta").write_text(json.dumps({"exit_code_by_key": codes}))


def test_counts_survivors_and_unchecked_as_not_killed(tmp_path: Path) -> None:
    _write(tmp_path, {"a": 1, "b": 0, "c": None, "d": 3})
    assert _load().count(tmp_path) == (2, 4)


@pytest.mark.parametrize("code", [1, 3])
def test_killed_codes_count_as_killed(tmp_path: Path, code: int) -> None:
    _write(tmp_path, {"a": code})
    assert _load().count(tmp_path) == (1, 1)


@pytest.mark.parametrize(
    "code", [0, 2, 5, 33, 34, 35, 36, 24, -24, 152, 255, -11, -9, 37, 99, None]
)
def test_other_codes_stay_in_total_only(tmp_path: Path, code: int | None) -> None:
    _write(tmp_path, {"a": code})
    assert _load().count(tmp_path) == (0, 1)


def test_percent_of_empty_total_is_zero() -> None:
    assert _load().percent(0, 0) == 0.0
    assert _load().percent(1, 4) == 25.0


def _pyproject(tmp_path: Path, *entries: str) -> str:
    path = tmp_path / "pyproject.toml"
    path.write_text(f"[tool.mutmut]\nsource_paths = {json.dumps(entries)}\n")
    return str(path)


def _codes(killed: int) -> dict[str, int | None]:
    return {str(i): (1 if i < killed else 0) for i in range(100)}


def test_passes_at_the_threshold_and_fails_below(tmp_path: Path) -> None:
    module = _load()
    minimum = module.MIN_KILLED_PERCENT
    argv = ["x", str(tmp_path), _pyproject(tmp_path, "pkg/")]
    _write(tmp_path, _codes(minimum))
    assert module.main(argv) == 0
    _write(tmp_path, _codes(minimum - 1))
    assert module.main(argv) == 1


def test_a_weak_module_fails_next_to_a_strong_package(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Both entries together reach the threshold; the small one alone does not."""
    strong: dict[str, int | None] = {str(i): 1 for i in range(10_000)}
    _write(tmp_path, strong)
    (tmp_path / "core").mkdir()
    (tmp_path / "core" / "weak.py.meta").write_text(json.dumps({"exit_code_by_key": _codes(50)}))
    argv = ["x", str(tmp_path), _pyproject(tmp_path, "pkg/", "core/weak.py")]
    assert _load().main(argv) == 1
    out = capsys.readouterr().out
    assert "PASS pkg/: 10000/10000" in out
    assert "FAIL core/weak.py: 50/100" in out


@pytest.mark.parametrize("entry", ["gone/", "core/gone.py"])
def test_fails_when_an_entry_has_no_mutants(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], entry: str
) -> None:
    _write(tmp_path, {"a": 1})
    assert _load().main(["x", str(tmp_path), _pyproject(tmp_path, "pkg/", entry)]) == 1
    assert f"FAIL {entry}: no mutants found" in capsys.readouterr().out


def test_fails_on_an_empty_scope(tmp_path: Path) -> None:
    assert _load().main(["x", str(tmp_path), _pyproject(tmp_path)]) == 1


def test_scope_is_read_from_the_project_file() -> None:
    entries = _load().scope(SCRIPT.parents[1] / "pyproject.toml")
    assert "src/core/answers.py" in entries

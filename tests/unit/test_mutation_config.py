"""The mutation scope in pyproject.toml, CONTRIBUTING.md and CI must agree."""

import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SRC = [
    "src/agents/fetch/",
    "src/agents/bureaucracy_assistant/",
    "src/core/documents.py",
    "src/core/answers.py",
]
TESTS = [
    "tests/unit/agents/fetch/",
    "tests/unit/agents/bureaucracy_assistant/",
    "tests/unit/core/test_documents.py",
    "tests/unit/core/test_answers.py",
]


def _mutmut() -> dict[str, object]:
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    return data["tool"]["mutmut"]


def test_config_names_the_scope() -> None:
    cfg = _mutmut()
    assert cfg["source_paths"] == SRC
    assert cfg["pytest_add_cli_args_test_selection"] == TESTS
    assert cfg["also_copy"] == ["src/", "data/procedures/"]


def test_seed_procedures_are_copied_into_mutants() -> None:
    also_copy = _mutmut()["also_copy"]
    assert isinstance(also_copy, list)
    assert "data/procedures/" in also_copy
    assert (ROOT / "data/procedures").is_dir()


def test_scope_paths_exist() -> None:
    assert [path for path in SRC + TESTS if not (ROOT / path).exists()] == []


@pytest.mark.parametrize("name", ["CONTRIBUTING.md", ".github/workflows/ci.yml"])
def test_docs_and_workflow_name_every_scope_path(name: str) -> None:
    text = (ROOT / name).read_text(encoding="utf-8")
    assert [path for path in SRC + TESTS if path.rstrip("/") not in text] == []

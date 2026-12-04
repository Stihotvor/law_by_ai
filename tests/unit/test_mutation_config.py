"""The mutation scope in pyproject.toml, CONTRIBUTING.md and CI must agree."""

import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ["src/agents/fetch/", "src/agents/bureaucracy_assistant/"]
TESTS = ["tests/unit/agents/fetch/", "tests/unit/agents/bureaucracy_assistant/"]


def _mutmut() -> dict[str, object]:
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    return data["tool"]["mutmut"]


def test_config_names_both_packages() -> None:
    cfg = _mutmut()
    assert cfg["source_paths"] == SRC
    assert cfg["pytest_add_cli_args_test_selection"] == TESTS
    assert cfg["also_copy"] == ["src/", "data/procedures/"]


def test_seed_procedures_are_copied_into_mutants() -> None:
    also_copy = _mutmut()["also_copy"]
    assert isinstance(also_copy, list)
    assert "data/procedures/" in also_copy
    assert (ROOT / "data/procedures").is_dir()


def test_docs_name_new_package() -> None:
    text = (ROOT / "CONTRIBUTING.md").read_text(encoding="utf-8")
    assert "src/agents/bureaucracy_assistant" in text
    assert "tests/unit/agents/bureaucracy_assistant" in text


def test_workflow_checks_both_paths() -> None:
    text = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert "src/agents/bureaucracy_assistant" in text
    assert "tests/unit/agents/bureaucracy_assistant" in text

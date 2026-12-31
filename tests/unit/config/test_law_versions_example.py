"""The ready ``LAW_VERSIONS`` line of ``docker/.env.example`` parses and names every law."""

from pathlib import Path

import pytest

from config.settings import get_settings

_EXAMPLE = Path(__file__).parents[3] / "docker" / ".env.example"


def test_the_example_line_loads_the_laws_of_the_charter(monkeypatch: pytest.MonkeyPatch) -> None:
    prefix = "# LAW_VERSIONS="
    (line,) = [
        row.removeprefix(prefix)
        for row in _EXAMPLE.read_text(encoding="utf-8").splitlines()
        if row.startswith(prefix)
    ]
    monkeypatch.setenv("LAW_VERSIONS", line)
    get_settings.cache_clear()

    assert [law for law, _ in get_settings().law_versions] == [
        "DU/1964/93",  # Civil Code
        "DU/1964/59",  # Family and Guardianship Code
        "DU/1974/141",  # Labour Code
        "DU/1991/350",  # personal income tax
        "DU/2013/1650",  # foreigners
        "DU/2010/1700",  # equal treatment
    ]

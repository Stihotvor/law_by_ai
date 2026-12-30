"""Home page: the loaded laws and the count of approved documents. No database."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from streamlit.testing.v1 import AppTest

PAGE = str(Path(__file__).resolve().parents[3] / "src" / "ui" / "views" / "home.py")


@pytest.fixture
def store() -> Iterator[MagicMock]:
    store = MagicMock()
    store.law_version_store.return_value.loaded.return_value = [
        ("DU/1964/93", "Kodeks cywilny", date(2024, 1, 1)),
        ("DU/1974/141", "", date(2023, 6, 30)),
    ]
    store.list_documents.return_value = SimpleNamespace(total=7)
    with patch("ui.components.auth.get_store", return_value=store):
        yield store


def _texts(at: AppTest) -> list[str]:
    return [t.value for t in at.text]


def _run() -> AppTest:
    at = AppTest.from_file(PAGE, default_timeout=30).run()
    assert not at.exception
    return at


def test_lists_the_laws_and_counts_approved_documents(store: MagicMock) -> None:
    texts = _texts(_run())

    assert "Kodeks cywilny (DU/1964/93): amendments included up to 2024-01-01" in texts
    assert "DU/1974/141: amendments included up to 2023-06-30" in texts
    assert "Approved documents: 7" in texts
    assert "A law that is not listed here is not covered by Law on a date." in texts
    store.list_documents.assert_called_once_with(status="approved", limit=1)


def test_says_when_no_law_is_loaded(store: MagicMock) -> None:
    store.law_version_store.return_value.loaded.return_value = []

    assert "No law texts with dates are stored yet." in _texts(_run())


def test_a_failed_law_read_keeps_the_count(store: MagicMock) -> None:
    store.law_version_store.return_value.loaded.side_effect = RuntimeError("secret")

    at = _run()

    assert [e.value for e in at.error] == ["The list of laws cannot be read now."]
    assert "Approved documents: 7" in _texts(at)


def test_a_failed_count_keeps_the_laws(store: MagicMock) -> None:
    store.list_documents.side_effect = RuntimeError("secret")

    at = _run()

    assert [e.value for e in at.error] == ["The documents cannot be counted now."]
    assert any("Kodeks cywilny" in t for t in _texts(at))

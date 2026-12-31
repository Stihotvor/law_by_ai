"""Wordings to review page: admin only, one table, fixed error text. No database."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from streamlit.testing.v1 import AppTest

from core.law_versions.build import ArticleVersion, StartBasis, Status
from core.law_versions.search import InForce
from ui.components.no_access import NO_ACCESS_MESSAGE

PAGE = str(Path(__file__).resolve().parents[3] / "src" / "ui" / "views" / "law_review.py")
UNTIL = date(2024, 1, 1)
VERSION = ArticleVersion(
    "22^1",
    0,
    date(2020, 1, 1),
    date(2021, 1, 1),
    "text",
    Status.REVIEW,
    "DU/2020/1 art. 1",
    StartBasis.PARSED,
    "Kodeks cywilny",
    doubt="DU/2020/1 art. 1: article not found",
)


@pytest.fixture
def store() -> Iterator[MagicMock]:
    fake = MagicMock()
    fake.law_version_store.return_value.under_review.return_value = [
        InForce("DU/1964/93", VERSION, UNTIL, StartBasis.PARSED)
    ]
    with patch("ui.components.auth._store", lambda: fake):
        yield fake


def _open(role: str = "admin") -> Any:
    at = AppTest.from_file(PAGE, default_timeout=30)
    at.session_state["user"] = {"id": "u1", "role": role, "email": "a@x.com"}
    at.run()
    assert not at.exception
    return at


def _table(at: Any) -> list[dict[str, Any]]:
    return at.dataframe[0].value.to_dict("records")


def test_a_row_names_the_article_the_dates_the_reason_and_the_links(store: MagicMock) -> None:
    at = _open()

    assert _table(at) == [
        {
            "Law": "Kodeks cywilny (DU/1964/93)",
            "Article": "22^1",
            "Start": "2020-01-01",
            "End": "2020-12-31",
            "Why": "DU/2020/1 art. 1: article not found",
            "Set by": "DU/2020/1 art. 1",
            "Official source": "https://api.sejm.gov.pl/eli/acts/DU/2020/1/text.html",
            "The source is": (
                "Amending act DU/2020/1. No consolidated text loaded has this wording."
            ),
            "On that day": "law?law=DU%2F1964%2F93&article=22%5E1&date=2020-01-01",
        }
    ]


def test_unknown_dates_reason_and_source_are_not_guessed(store: MagicMock) -> None:
    old = replace(
        VERSION,
        valid_from=date(1940, 1, 1),
        start_basis=StartBasis.UNKNOWN,
        law_title="",
        source="",
        doubt="",
    )
    store.law_version_store.return_value.under_review.return_value = [
        InForce("DU/1964/93", old, UNTIL, None)
    ]

    row = _table(_open())[0]

    assert (row["Start"], row["End"]) == ("already on 1940-01-01", "not known")
    assert row["Why"] == "Not recorded until the next update"
    assert row["Official source"] is None
    assert row["On that day"] is None


def test_a_wording_with_no_text_has_no_source_link(store: MagicMock) -> None:
    store.law_version_store.return_value.under_review.return_value = [
        InForce("DU/1964/93", replace(VERSION, text=None), UNTIL, None)
    ]

    row = _table(_open())[0]

    assert row["Official source"] is None
    assert row["The source is"] == "No text is stored for this wording."


def test_nothing_to_review(store: MagicMock) -> None:
    store.law_version_store.return_value.under_review.return_value = []

    at = _open()

    assert not at.dataframe
    assert at.text[-1].value == "No stored wording is marked for review."


def test_a_store_failure_shows_one_fixed_text(store: MagicMock) -> None:
    store.law_version_store.return_value.under_review.side_effect = RuntimeError("secret")

    at = _open()

    assert [e.value for e in at.error] == ["The law texts cannot be read now. Try again later."]


def test_a_user_is_refused_before_any_read(store: MagicMock) -> None:
    at = _open("user")

    assert [w.value for w in at.warning] == [NO_ACCESS_MESSAGE]
    store.law_version_store.assert_not_called()

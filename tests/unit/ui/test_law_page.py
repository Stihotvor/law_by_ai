"""Law on a date page: the form, the quota, and what is shown. No database and no model."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from fakes.valkey import FakeRedis
from streamlit.testing.v1 import AppTest

from core.law_versions.build import ArticleVersion, StartBasis, Status
from core.law_versions.search import InForce, LawHit

PAGE = str(Path(__file__).resolve().parents[3] / "src" / "ui" / "views" / "law.py")
UNTIL = date(2024, 1, 1)


def _hit(article: str, status: Status, basis: StartBasis = StartBasis.PARSED) -> LawHit:
    version = ArticleVersion(
        article, 0, date(2020, 1, 1), date(2025, 1, 1), f"text {article}", status, "", basis
    )
    return LawHit("DU/1964/93", version, UNTIL, 0.9)


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch) -> Iterator[SimpleNamespace]:
    monkeypatch.delenv("LAW_ANSWERS_WRITTEN", raising=False)
    monkeypatch.delenv("ASK_QUESTIONS_MAX", raising=False)
    store, search, llm = MagicMock(), MagicMock(), MagicMock()
    store.law_version_store.return_value.known_until.return_value = UNTIL
    search.search.return_value = [
        _hit("1", Status.VERIFIED),
        _hit("2", Status.REVIEW, StartBasis.UNKNOWN),
    ]
    search.read.return_value = []
    llm.__enter__.return_value = llm
    llm.chat.return_value = "Written [1]."
    with (
        patch("ui.components.auth.get_current_user", return_value={"id": "u1"}),
        patch("ui.components.auth.get_store", return_value=store),
        patch("ui.components.auth.get_redis", return_value=FakeRedis()),
        patch("ui.search_service.get_law_search", return_value=search),
        patch("core.llm.client.LLMClient", return_value=llm),
    ):
        yield SimpleNamespace(store=store, search=search, llm=llm)


def _ask(question: str = "Who inherits?", on: date | None = date(2023, 5, 1)) -> AppTest:
    at = AppTest.from_file(PAGE, default_timeout=30).run()
    at.text_area[0].input(question)
    if on is not None:
        at.date_input[0].set_value(on)
    return at.button[0].click().run()


def _texts(at: AppTest) -> list[str]:
    return [t.value for t in at.text]


def test_shows_the_dated_articles_without_a_model(world: SimpleNamespace) -> None:
    at = _ask()

    assert not at.exception
    texts = _texts(at)
    assert "text 1" in texts
    assert "Art. 2, DU/1964/93" in texts
    assert "In force from 2020-01-01 to 2024-12-31" in texts
    assert "In force already on 2020-01-01 to 2024-12-31" in texts
    assert [w.value for w in at.warning] == ["This wording is not certain and needs a check."]
    world.llm.chat.assert_not_called()


def test_writes_a_text_when_allowed(
    world: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LAW_ANSWERS_WRITTEN", "true")

    at = _ask()

    assert not at.exception
    assert "Written [1]." in _texts(at)
    assert "[1] Art. 1, DU/1964/93" in _texts(at)


def test_says_why_there_is_no_text(world: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LAW_ANSWERS_WRITTEN", "true")
    world.llm.chat.return_value = "Uncited."

    at = _ask()

    assert "did not cite" in at.warning[0].value
    assert "Uncited." not in _texts(at)


def test_nothing_found(world: SimpleNamespace) -> None:
    world.search.search.return_value = []

    assert any("No article close" in t for t in _texts(_ask()))


@pytest.mark.parametrize(("question", "on"), [("  ", date(2023, 5, 1)), ("Q?", None)])
def test_needs_a_question_and_a_date(world: SimpleNamespace, question: str, on: date) -> None:
    at = _ask(question, on)

    assert at.error[0].value.startswith("Enter a question")
    world.search.search.assert_not_called()


def test_search_failure_shows_a_fixed_text(world: SimpleNamespace) -> None:
    world.search.search.side_effect = RuntimeError("secret")

    at = _ask()

    assert [e.value for e in at.error] == ["The law texts cannot be searched now. Try again later."]


def test_quota_stops_the_search(world: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ASK_QUESTIONS_MAX", "1")
    at = _ask()

    at = at.button[0].click().run()

    assert at.error[0].value.startswith("Too many questions")
    assert world.search.search.call_count == 1


def test_quota_failure_refuses(world: SimpleNamespace) -> None:
    with patch("core.security.actor_throttle.ActorThrottle.hit", side_effect=OSError):
        at = _ask()

    assert at.error[0].value.startswith("Questions are not available")
    world.search.search.assert_not_called()


@pytest.mark.parametrize(
    ("known", "shown"), [(None, "No law texts with dates"), (OSError, "cannot be searched")]
)
def test_no_versions_or_no_database(world: SimpleNamespace, known: Any, shown: str) -> None:
    reader = world.store.law_version_store.return_value.known_until
    reader.return_value = known
    reader.side_effect = known

    at = AppTest.from_file(PAGE, default_timeout=30).run()

    assert any(shown in e.value for e in [*at.text, *at.error])
    assert len(at.button) == 0


def test_shows_the_referred_articles(world: SimpleNamespace) -> None:
    first = _hit("1", Status.VERIFIED)
    world.search.search.return_value = [
        replace(first, version=replace(first.version, text="See art. 5."))
    ]
    version = ArticleVersion("5", 0, date(2020, 1, 1), None, "text five", Status.VERIFIED)
    world.search.read.return_value = [InForce("DU/1964/93", version, UNTIL)]

    at = _ask()

    assert not at.exception
    assert "Referred to by Art. 1, DU/1964/93" in _texts(at)
    assert "text five" in _texts(at)

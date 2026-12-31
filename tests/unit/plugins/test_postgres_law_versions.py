"""The row mapping of the reads; their SQL is covered by the integration tests."""

from dataclasses import replace
from datetime import date
from types import SimpleNamespace
from typing import Any, ClassVar, Self

import pytest
from sqlalchemy.dialects import postgresql

from core.law_versions.build import ArticleVersion, Status
from core.law_versions.search import InForce, WordMatches
from plugins.relational_db import law_versions
from plugins.relational_db.law_versions import PostgresLawVersionStore

LAW, UNTIL = "DU/2000/1", date(2024, 1, 1)
ROW = SimpleNamespace(
    law_key=LAW,
    article="1",
    position=0,
    valid_from=date(2022, 1, 1),
    valid_to=None,
    content="a",
    status="verified",
    source="",
    start_basis="parsed",
    law_title="",
    location="",
    printed_in="",
    doubt="",
    known_until=UNTIL,
)
VERSION = ArticleVersion("1", 0, date(2022, 1, 1), None, "a", Status.VERIFIED)


class FakeSession:
    def __init__(self, _engine: object) -> None:
        pass

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        pass

    def scalars(self, _statement: object) -> Any:
        return [ROW]

    def scalar(self, _statement: object) -> Any:
        return UNTIL

    def execute(self, statement: object, _params: object = None) -> Any:
        if [c["name"] for c in statement.column_descriptions] == ["article", "location"]:  # type: ignore[attr-defined]
            return [("10", ""), ("2", "Tytuł I")]
        # in_force selects the row and how the next wording starts; loaded three columns.
        if len(statement.column_descriptions) == 2:  # type: ignore[attr-defined]
            return [(ROW, None)]
        return [(LAW, "Title", UNTIL)]


def test_maps_the_rows(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(law_versions, "Session", FakeSession)
    store = PostgresLawVersionStore(None)  # type: ignore[arg-type]

    assert store.newest(LAW) == [VERSION]
    assert store.in_force([(LAW, "1")], UNTIL) == [InForce(LAW, VERSION, UNTIL, None)]
    assert store.in_force([], UNTIL) == []
    assert store.known_until() == UNTIL
    assert store.loaded() == [(LAW, "Title", UNTIL)]
    assert store.contents(LAW, UNTIL) == [("2", "Tytuł I"), ("10", "")]


class WriteSession(FakeSession):
    """No stored build; records what an insert binds."""

    inserted: ClassVar[list[object]] = []

    def begin(self) -> Self:
        return self

    def scalars(self, _statement: object) -> Any:
        return SimpleNamespace(all=list)

    def execute(self, statement: object, _params: object = None) -> Any:
        self.inserted.append(statement)


def test_a_save_stores_the_word_vector_of_each_text(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(law_versions, "Session", WriteSession)
    store = PostgresLawVersionStore(None)  # type: ignore[arg-type]

    assert store.save(LAW, [VERSION, replace(VERSION, article="2", text=None)], UNTIL)

    sql = str(WriteSession.inserted[-1].compile(dialect=postgresql.dialect()))  # type: ignore[attr-defined]
    assert sql.count("to_tsvector") == 2  # location and text of the one article with a text


class WordSession(FakeSession):
    def scalar(self, _statement: object) -> Any:
        return 7

    def execute(self, statement: object, _params: object = None) -> Any:
        return [(LAW, "1", True, False)]


def test_maps_the_word_matches(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(law_versions, "Session", WordSession)
    store = PostgresLawVersionStore(None)  # type: ignore[arg-type]

    matches = store.word_matches([("rok",), ("termin",)], UNTIL)

    assert matches == WordMatches(7, [((LAW, "1"), frozenset({0}))])

"""The row mapping of the reads; their SQL is covered by the integration tests."""

from datetime import date
from types import SimpleNamespace
from typing import Self

import pytest

from core.law_versions.build import ArticleVersion, Status
from core.law_versions.search import InForce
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

    def scalars(self, _statement: object) -> list[SimpleNamespace]:
        return [ROW]

    def scalar(self, _statement: object) -> date:
        return UNTIL

    def execute(self, statement: object) -> list[tuple]:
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

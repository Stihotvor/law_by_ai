from typing import Any

import pytest

from data.models import SourceFileRow
from plugins.relational_db import source_files
from storage.source_archive import SourceRecord


class FakeSession:
    row: SourceFileRow | None = None
    executed: list[Any]

    def __init__(self, _engine: object) -> None: ...

    def __enter__(self) -> "FakeSession":
        return self

    def __exit__(self, *_: object) -> None: ...

    def begin(self) -> "FakeSession":
        return self

    def scalars(self, _statement: object) -> "FakeSession":
        return self

    def first(self) -> SourceFileRow | None:
        return self.row

    def execute(self, statement: Any) -> None:
        self.executed.append(statement.compile().params)


def test_maps_a_row_and_a_record(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(source_files, "Session", FakeSession)
    monkeypatch.setattr(FakeSession, "executed", [], raising=False)
    index = source_files.PostgresSourceIndex(None)  # type: ignore[arg-type]
    record = SourceRecord("a", "b", 3, "c")

    assert index.newest("a") is None
    index.add(record)
    monkeypatch.setattr(
        FakeSession, "row", SourceFileRow(address="a", sha256="b", size=3, changed="c")
    )

    assert index.newest("a") == record
    assert FakeSession.executed == [{"address": "a", "sha256": "b", "size": 3, "changed": "c"}]

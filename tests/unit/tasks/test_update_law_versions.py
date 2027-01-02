from __future__ import annotations

from contextlib import AbstractContextManager, nullcontext
from datetime import date
from typing import ClassVar, cast

import pytest
from sqlalchemy import Engine

from config.settings import get_settings
from core.law_versions.update import LawBuild
from storage.advisory_lock import AdvisoryLockTimeout
from storage.source_archive import SourceArchive
from tasks import law_versions as task

indexed: list[str] = []


class FakeSource:
    made: ClassVar[list[FakeSource]] = []

    def __init__(self, archive: object = None) -> None:
        self.archive = archive
        self.closed = False
        FakeSource.made.append(self)

    def close(self) -> None:
        self.closed = True


class FakeStore:
    def __init__(self, _engine: object) -> None:
        pass

    def save(self, law: str, versions: list, known_until: date, **_: object) -> bool:
        return law.endswith("/1")

    def newest(self, law: str) -> list[str]:
        return [law]


class FakeEngine:
    def connect(self) -> AbstractContextManager[None]:
        return nullcontext()

    def dispose(self) -> None:
        pass


def _build(_source: object, law: str, _first: str, today: date) -> LawBuild:
    if law.endswith("/3"):
        raise ValueError("bad act")
    return LawBuild([], today)


def _index(law: str, versions: list) -> None:
    indexed.extend(versions)
    if law.endswith("/2"):
        raise ValueError("no vectors")


def _patch(monkeypatch: pytest.MonkeyPatch, laws: str) -> None:
    monkeypatch.setenv("LAW_VERSIONS", laws)
    get_settings.cache_clear()
    FakeSource.made = []
    monkeypatch.setattr(task, "SejmActSource", FakeSource)
    monkeypatch.setattr(task, "_archive", lambda _engine: "the archive")
    monkeypatch.setattr(task, "PostgresLawVersionStore", FakeStore)
    monkeypatch.setattr(task, "create_engine", lambda *_, **__: FakeEngine())
    monkeypatch.setattr(task, "build_law", _build)
    monkeypatch.setattr(task, "_index", _index)
    monkeypatch.setattr(task, "advisory_lock", lambda *_: nullcontext())


def test_counts_what_happened_to_each_law(monkeypatch: pytest.MonkeyPatch) -> None:
    pairs = ",".join(f"DU/2000/{n}:DU/2022/9" for n in (1, 2, 3))
    _patch(monkeypatch, pairs)

    assert task.update_law_versions() == {
        "saved": 1,
        "unchanged": 1,
        "failed": 1,
        "unindexed": 1,
        "busy": 0,
    }
    # A source keeps what it read, so each law has its own and gives it up.
    assert {source.archive for source in FakeSource.made} == {"the archive"}
    assert [source.closed for source in FakeSource.made] == [True, True, True]
    # The law whose new build failed gets its stored build indexed too.
    assert indexed == ["DU/2000/1", "DU/2000/2", "DU/2000/3"]


def test_does_nothing_without_laws(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch(monkeypatch, "")

    assert task.update_law_versions() == {
        "saved": 0,
        "unchanged": 0,
        "failed": 0,
        "unindexed": 0,
        "busy": 0,
    }


def test_refuses_an_entry_that_is_not_a_law(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch(monkeypatch, "DU/2000/1")

    with pytest.raises(ValueError, match="LAW_VERSIONS"):
        task.update_law_versions()


def test_a_law_without_a_stored_build_is_not_indexed() -> None:
    task._index("DU/2000/1", [])


def test_changes_nothing_while_another_run_holds_the_lock(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch(monkeypatch, "DU/2000/1:DU/2022/9")

    def held(*_: object) -> None:
        raise AdvisoryLockTimeout(1, 0, None)

    monkeypatch.setattr(task, "advisory_lock", held)
    indexed.clear()

    counts = task.update_law_versions()

    assert counts == {"saved": 0, "unchanged": 0, "failed": 0, "unindexed": 0, "busy": 1}
    assert indexed == []


def test_builds_the_archive_from_the_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MINIO_ENDPOINT", "files.test:8333")
    get_settings.cache_clear()

    assert isinstance(task._archive(cast(Engine, FakeEngine())), SourceArchive)

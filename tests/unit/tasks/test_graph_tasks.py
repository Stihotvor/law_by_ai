"""Graph tasks with fakes: failures, the time limit, the lock, the rebuild."""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import pytest

from plugins.relational_db.graph_sync import QueueItem
from storage.advisory_lock import AdvisoryLockTimeout
from storage.memgraph import GraphStoreError
from tasks import graph

SECRET = "text of a private document"  # noqa: S105


class FakeEngine:
    def __init__(self) -> None:
        self.disposed = False

    def dispose(self) -> None:
        self.disposed = True

    @contextmanager
    def connect(self) -> Iterator[None]:
        yield


class World:
    """The queue, the graph and the sync in one fake."""

    def __init__(self) -> None:
        self.engine = FakeEngine()
        self.items: list[QueueItem] = []
        self.errors: dict[str, Exception] = {}
        self.schema_error: Exception | None = None
        self.done_ids: list[str] = []
        self.failures: list[tuple[str, str]] = []
        self.added: list[str] = []
        self.schemas = 0

    def __call__(self, *_: Any, **__: Any) -> World:
        return self

    def __enter__(self) -> World:
        return self

    def __exit__(self, *_: object) -> None:
        return None

    def now(self) -> int:
        return 0

    def next(self, _start: int) -> QueueItem | None:
        return self.items.pop(0) if self.items else None

    def done(self, item: QueueItem) -> None:
        self.done_ids.append(item.document_id)

    def failed(self, item: QueueItem, error: str) -> None:
        self.failures.append((item.document_id, error))

    def pending(self) -> int:
        return 7

    def add(self, ids: list[str]) -> None:
        self.added = ids

    def ensure_schema(self) -> None:
        self.schemas += 1
        if self.schema_error is not None:
            raise self.schema_error

    def sync(self, document_id: str) -> None:
        if document_id in self.errors:
            raise self.errors[document_id]

    def document_ids(self) -> set[str]:
        return {"a", "orphan"}

    def current_law_ids(self) -> list[str]:
        return ["a", "b"]


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch) -> World:
    fake = World()
    monkeypatch.setattr(graph, "_make_engine", lambda: fake.engine)
    for name in (
        "PostgresGraphSyncQueue",
        "PostgresDocumentLinkStore",
        "MemgraphStore",
        "GraphSync",
    ):
        monkeypatch.setattr(graph, name, fake)

    @contextmanager
    def lock(*_: Any) -> Iterator[None]:
        yield

    monkeypatch.setattr(graph, "advisory_lock", lock)
    return fake


def test_empty_queue_does_not_touch_the_graph(world: World) -> None:
    assert graph.sync_graph() == {"synced": 0, "failed": 0}
    assert world.schemas == 0
    assert world.engine.disposed


def test_bad_document_is_kept_and_the_others_go_on(
    world: World, caplog: pytest.LogCaptureFixture
) -> None:
    world.items = [QueueItem(name, 1) for name in ("a", "bad", "c")]
    world.errors = {"bad": ValueError(SECRET)}
    with caplog.at_level(logging.INFO, logger=graph.__name__):
        assert graph.sync_graph() == {"synced": 2, "failed": 1}
    assert (world.done_ids, world.failures) == (["a", "c"], [("bad", "ValueError")])
    assert world.schemas == 1
    assert "document=bad ValueError" in caplog.text
    assert SECRET not in caplog.text


def test_memgraph_failure_is_recorded_logged_and_raised(
    world: World, caplog: pytest.LogCaptureFixture
) -> None:
    world.items = [QueueItem("a", 1), QueueItem("b", 1)]
    world.schema_error = GraphStoreError("ensure_schema")
    with pytest.raises(GraphStoreError):
        graph.sync_graph()
    assert world.failures == [("a", "GraphStoreError")]
    assert [item.document_id for item in world.items] == ["b"]
    assert "7 documents wait" in caplog.text
    assert world.engine.disposed


def test_run_stops_when_its_time_is_over(world: World) -> None:
    world.items = [QueueItem(str(n), 1) for n in range(5)]
    ticks = iter([0.0, 1.0, 2.0, graph.RUN_SECONDS + 1.0])
    engine: Any = world.engine
    assert graph._drain(engine, lambda: next(ticks)) == {"synced": 2, "failed": 0}


def test_second_run_is_skipped(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    @contextmanager
    def busy(*_: Any) -> Iterator[None]:
        raise AdvisoryLockTimeout(1, 0, None)
        yield

    monkeypatch.setattr(graph, "advisory_lock", busy)
    world.items = [QueueItem("a", 1)]
    assert graph.sync_graph() == {"synced": 0, "failed": 0}
    assert world.done_ids == []
    assert world.engine.disposed


def test_rebuild_queues_every_law_and_every_orphan(world: World) -> None:
    assert graph.rebuild_graph() == 3
    assert world.added == ["a", "b", "orphan"]
    assert world.engine.disposed


def test_graph_lock_is_not_the_migration_lock() -> None:
    assert graph.GRAPH_LOCK_KEY != 0x6C61775F6D6967

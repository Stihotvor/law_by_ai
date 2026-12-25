"""Unit tests for MemgraphStore: validation, configuration, tenant rule, error mapping."""

from __future__ import annotations

import asyncio
import socket
import threading
import time
from collections.abc import Callable, Iterator
from types import SimpleNamespace
from typing import Any

import pytest
from neo4j.exceptions import ClientError, ServiceUnavailable, TransientError

from core.security import PrincipalRequiredError, tenant_context
from storage import memgraph
from storage.memgraph import (
    SHARED,
    SHARED_VALUE,
    Dependency,
    Edge,
    GraphStoreError,
    LawGraph,
    MemgraphStore,
    Node,
    NodeNotFoundError,
    Relationship,
    Subgraph,
)

PASSWORD = "s3cret-graph-password"  # noqa: S105


def make_settings(**overrides: Any) -> Any:
    values = {
        "memgraph_url": "bolt://localhost:7687",
        "memgraph_user": "lawbyai",
        "memgraph_password": PASSWORD,
        "memgraph_timeout": 5.0,
        "memgraph_allow_plaintext": False,
    }
    return SimpleNamespace(**(values | overrides))


class FakeResult:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self.rows = rows

    async def consume(self) -> None:
        return None

    async def single(self) -> dict[str, Any] | None:
        return self.rows[0] if self.rows else None

    async def data(self) -> list[dict[str, Any]]:
        return self.rows


class FakeDriver:
    """Stands at the driver edge: records queries, answers from ``rows`` or raises."""

    def __init__(self) -> None:
        self.queries: list[tuple[str, dict[str, Any]]] = []
        self.rows: list[dict[str, Any]] = []
        self.reply: Callable[[dict[str, Any]], list[dict[str, Any]]] | None = None
        self.errors: list[BaseException] = []
        self.closed = False

    def session(self) -> FakeDriver:
        return self

    async def __aenter__(self) -> FakeDriver:
        return self

    async def __aexit__(self, *args: object) -> None:
        return None

    async def run(self, query: str, params: dict[str, Any] | None = None) -> FakeResult:
        self.queries.append((query, params or {}))
        if self.errors:
            raise self.errors.pop(0)
        return FakeResult(self.reply(params or {}) if self.reply else self.rows)

    async def execute_write(self, work: Any) -> Any:
        return await work(self)

    execute_read = execute_write

    async def close(self) -> None:
        self.closed = True


@pytest.fixture
def driver(monkeypatch: pytest.MonkeyPatch) -> FakeDriver:
    fake = FakeDriver()
    monkeypatch.setattr(memgraph.AsyncGraphDatabase, "driver", lambda *a, **k: fake)
    return fake


@pytest.fixture
def store(driver: FakeDriver) -> Iterator[MemgraphStore]:
    with MemgraphStore(make_settings()) as s:
        yield s


@pytest.mark.parametrize(
    "overrides",
    [
        {"memgraph_url": "neo4j://localhost:7687"},
        {"memgraph_url": "bolt+ssc://localhost:7687"},
        {"memgraph_url": "bolt://user:pw@localhost:7687"},
        {"memgraph_url": "bolt://"},
        {"memgraph_url": "bolt://memgraph:7687"},
        {"memgraph_user": ""},
        {"memgraph_password": ""},
        {"memgraph_timeout": float("inf")},
    ],
)
def test_bad_configuration_is_refused(driver: FakeDriver, overrides: dict[str, Any]) -> None:
    with pytest.raises(GraphStoreError) as info:
        MemgraphStore(make_settings(**overrides))
    assert info.value.operation == "configure"
    assert PASSWORD not in str(info.value)


@pytest.mark.parametrize(
    "overrides",
    [
        {"memgraph_url": "bolt+s://graph.example:7687"},
        {"memgraph_url": "bolt://memgraph:7687", "memgraph_allow_plaintext": True},
        {"memgraph_url": "bolt://memgraph:7687", "memgraph_user": "", "memgraph_password": ""},
    ],
)
def test_allowed_configuration(driver: FakeDriver, overrides: dict[str, Any]) -> None:
    MemgraphStore(make_settings(**overrides)).close()
    assert driver.closed


@pytest.mark.parametrize(
    ("call", "error"),
    [
        (lambda s: s.upsert_node("", "law", document_id="d", tenant_id="A"), ValueError),
        (lambda s: s.upsert_node("k" * 513, "law", document_id="d", tenant_id="A"), ValueError),
        (lambda s: s.upsert_node("k", "case", document_id="d", tenant_id="A"), ValueError),
        (lambda s: s.upsert_node("k", "law", document_id="d" * 65, tenant_id="A"), ValueError),
        (lambda s: s.upsert_node("k", "law", document_id="d", tenant_id="*shared*"), ValueError),
        (lambda s: s.upsert_node("k", "law", document_id="d"), PrincipalRequiredError),
        (
            lambda s: s.upsert_edge("a", "CITES]->() DELETE", "b", document_id="d", tenant_id="A"),
            ValueError,
        ),
        (lambda s: s.dependencies("k", "CITES", depth=0), ValueError),
        (lambda s: s.dependencies("k", "CITES", depth=6), ValueError),
        (lambda s: s.dependencies("k", "CITES", depth=True), ValueError),
        (lambda s: s.dependencies("k", "CITES", limit=501), ValueError),
        (lambda s: s.dependencies("k", "CITES", tenant_id="*shared*"), ValueError),
        (lambda s: s.related("k", []), ValueError),
        (lambda s: s.related("k", ["CITES", "x"]), ValueError),
        (lambda s: s.related("k", ["CITES"], direction="]->() DELETE"), ValueError),
        (lambda s: s.related("k", ["CITES"], kind="case"), ValueError),
        (lambda s: s.related("k", ["CITES"], depth=6), ValueError),
        (lambda s: s.related("k", ["CITES"], limit=501), ValueError),
        (
            lambda s: s.write_batch([Node("k", "case")], [], document_id="d", tenant_id="A"),
            ValueError,
        ),
        (lambda s: s.write_batch([Node("k", "law")], [], document_id="d"), PrincipalRequiredError),
        (
            lambda s: s.write_batch(
                [Node("k", "law")] * 50_001, [], document_id="d", tenant_id="A"
            ),
            ValueError,
        ),
        (
            lambda s: s.write_batch(
                [], [Edge("", Relationship.CITES, "b")], document_id="d", tenant_id="A"
            ),
            ValueError,
        ),
    ],
)
def test_bad_input_makes_no_query(
    driver: FakeDriver, store: MemgraphStore, call: Any, error: type[Exception]
) -> None:
    with pytest.raises(error):
        call(store)
    assert driver.queries == []


def test_read_tenant_rule(driver: FakeDriver, store: MemgraphStore) -> None:
    store.dependencies("k", "CITES")
    store.dependencies("k", "CITES", tenant_id="A")
    with tenant_context("B"):
        store.dependencies("k", "CITES")
    visible = [params["visible"] for _, params in driver.queries]
    assert visible == [[SHARED_VALUE], ["A", SHARED_VALUE], ["B", SHARED_VALUE]]


def test_own_copy_wins(driver: FakeDriver, store: MemgraphStore) -> None:
    copies = [[SHARED_VALUE, "law", "shared-doc"], ["A", "article", "own-doc"]]
    driver.rows = [{"key": "k2", "depth": 1, "copies": copies}]
    assert store.dependencies("k1", "CITES", tenant_id="A") == [
        Dependency("k2", "article", "own-doc", 1)
    ]


def test_related_reads_only_visible_data(driver: FakeDriver, store: MemgraphStore) -> None:
    assert store.related("k", ["CITES", "AMENDS"], tenant_id="A") == Subgraph(None, (), (), False)
    assert [params["visible"] for _, params in driver.queries] == [["A", SHARED_VALUE]] * 3


def test_batch_reports_edges_that_were_not_written(
    driver: FakeDriver, store: MemgraphStore
) -> None:
    edges = [
        Edge("a", Relationship.CITES, "b"),
        Edge("a", Relationship.AMENDS, "missing"),
        Edge("c", Relationship.AMENDS, "d"),
    ]
    driver.reply = lambda params: [
        {"written": row["index"]} for row in params["rows"] if row["target"] != "missing"
    ]
    assert store.write_batch([], edges, document_id="d", tenant_id="A") == [edges[1]]
    assert store.write_batch([], [], document_id="d", tenant_id="A") == []


def test_replace_law_moves_only_the_links_of_its_tenant(
    driver: FakeDriver, store: MemgraphStore
) -> None:
    edge = Edge("DU/1/1", Relationship.CITES, "DU/1/2")
    law = LawGraph("d", (Node("DU/1/2", "law"),), (Edge("DU/1/2", Relationship.CITES, "DU/1/3"),))
    store.replace_law("DU/1/2", law, [("A", "x", edge)], tenant_id="A")
    # Two deletes of the law, two of links to the shared copy, nodes, own edges, incoming.
    assert len(driver.queries) == 7
    assert driver.queries[-1][1]["rows"][0]["tenant"] == "A"
    driver.queries.clear()
    store.replace_law("DU/1/2", None, [(SHARED, "x", edge)], tenant_id=SHARED)
    assert len(driver.queries) == 3
    assert driver.queries[-1][1]["rows"][0]["tenant"] == SHARED_VALUE


def test_replace_law_sends_many_incoming_links_in_parts(
    driver: FakeDriver, store: MemgraphStore
) -> None:
    links = [("A", "x", Edge(f"DU/1/{n}", Relationship.CITES, "DU/2/1")) for n in range(5001)]
    store.replace_law("DU/2/1", None, links, tenant_id=SHARED)
    sizes = [len(params["rows"]) for _, params in driver.queries if "rows" in params]
    assert sizes == [5000, 1]


def test_schema_waits_for_other_queries(driver: FakeDriver, store: MemgraphStore) -> None:
    driver.errors = [TransientError("Cannot get read-only access to the storage")]
    store.ensure_schema()
    statements = [query for query, _ in driver.queries]
    assert statements == [memgraph._SCHEMA[0], *memgraph._SCHEMA]


def test_document_calls(driver: FakeDriver, store: MemgraphStore) -> None:
    store.remove_document("d")
    assert [params for _, params in driver.queries] == [{"document_id": "d"}] * 2
    driver.rows = [{"tenant": "A", "key": "k", "id": "d"}]
    assert store.keys_of_document("d") == [("A", "k")]
    assert store.document_ids() == {"d"}


def test_missing_endpoint_raises(driver: FakeDriver, store: MemgraphStore) -> None:
    driver.rows = [{"written": 0}]
    with pytest.raises(NodeNotFoundError):
        store.upsert_edge("a", "CITES", "b", document_id="d", tenant_id="A")


def test_lost_race_is_retried(driver: FakeDriver, store: MemgraphStore) -> None:
    class LostRace(ClientError):
        def __getattribute__(self, name: str) -> Any:
            if name == "message":
                return "Unable to commit due to unique constraint violation"
            return super().__getattribute__(name)

    driver.errors = [LostRace()]
    store.upsert_node("k", "law", document_id="d", tenant_id="A")
    assert len(driver.queries) == 2


@pytest.mark.parametrize("error", [ServiceUnavailable(PASSWORD), OSError(PASSWORD)])
def test_errors_hold_no_server_text(
    driver: FakeDriver, store: MemgraphStore, error: Exception
) -> None:
    driver.errors = [error]
    with pytest.raises(GraphStoreError) as info:
        store.ping()
    assert str(info.value) == f"memgraph ping failed: {type(error).__name__}"
    assert info.value.__cause__ is None


@pytest.fixture
def silent_server() -> Iterator[int]:
    """A server that accepts connections and never answers."""
    server = socket.create_server(("127.0.0.1", 0))
    accepted: list[socket.socket] = []

    def accept() -> None:
        try:
            while True:
                accepted.append(server.accept()[0])
        except OSError:
            return

    threading.Thread(target=accept, daemon=True).start()
    yield server.getsockname()[1]
    server.close()
    for connection in accepted:
        connection.close()


def test_silent_server_hits_the_deadline(silent_server: int) -> None:
    settings = make_settings(memgraph_url=f"bolt://127.0.0.1:{silent_server}")
    start = time.monotonic()
    with MemgraphStore(settings, timeout=0.5) as store, pytest.raises(GraphStoreError):
        store.ping()
    assert time.monotonic() - start < 3


def test_busy_store_times_out(driver: FakeDriver) -> None:
    store = MemgraphStore(make_settings(), timeout=0.05)
    assert store._lock.acquire()
    with pytest.raises(GraphStoreError, match="TimeoutError"):
        store.ping()
    store._lock.release()
    store.close()
    store.close()


def test_not_usable_inside_an_event_loop(store: MemgraphStore) -> None:
    async def call() -> None:
        store.ping()

    with pytest.raises(RuntimeError):
        asyncio.run(call())

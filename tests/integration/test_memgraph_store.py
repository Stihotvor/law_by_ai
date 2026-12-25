"""Integration tests for MemgraphStore against a real Memgraph (``MEMGRAPH_URL``).

The database is shared by all tests and xdist workers, so every test uses its own
node keys.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor

import pytest
from neo4j import GraphDatabase

from config.settings import Settings
from core.health import probe_memgraph
from storage.memgraph import (
    SHARED,
    Dependency,
    GraphStoreError,
    MemgraphStore,
    NodeNotFoundError,
)

pytestmark = pytest.mark.integration


@pytest.fixture
def store() -> Iterator[MemgraphStore]:
    with MemgraphStore(Settings()) as s:
        try:
            s.ensure_schema()
        except GraphStoreError:
            # Two workers can create the schema at once.
            s.ensure_schema()
        yield s


@pytest.fixture
def key() -> str:
    """Key prefix that no other test uses."""
    return f"it-{uuid.uuid4().hex}"


def _keys(found: list[Dependency], prefix: str) -> list[str]:
    return [d.key.removeprefix(prefix) for d in found]


def test_two_laws_linked_and_read(store: MemgraphStore, key: str) -> None:
    store.upsert_node(f"{key}a", "law", document_id="doc-a", tenant_id=SHARED)
    store.upsert_node(f"{key}b", "law", document_id="doc-b", tenant_id=SHARED)
    store.upsert_edge(f"{key}a", "CITES", f"{key}b", document_id="doc-a", tenant_id=SHARED)
    assert store.dependencies(f"{key}a", "CITES") == [Dependency(f"{key}b", "law", "doc-b", 1)]
    assert store.dependencies(f"{key}a", "AMENDS") == []
    assert store.dependencies(f"{key}b", "CITES") == []


def test_depth_cycle_and_limit(store: MemgraphStore, key: str) -> None:
    for name in "abcd":
        store.upsert_node(f"{key}{name}", "article", document_id="d", tenant_id="A")
    for source, target in ("ab", "bc", "cd", "ca"):
        store.upsert_edge(
            f"{key}{source}", "PART_OF", f"{key}{target}", document_id="d", tenant_id="A"
        )
    near = store.dependencies(f"{key}a", "PART_OF", tenant_id="A")
    far = store.dependencies(f"{key}a", "PART_OF", depth=5, tenant_id="A")
    first = store.dependencies(f"{key}a", "PART_OF", depth=5, limit=2, tenant_id="A")
    assert _keys(near, key) == ["b"]
    assert [(d.key.removeprefix(key), d.depth) for d in far] == [("b", 1), ("c", 2), ("d", 3)]
    assert _keys(first, key) == ["b", "c"]


def test_tenants_do_not_see_each_other(store: MemgraphStore, key: str) -> None:
    store.upsert_node(f"{key}law", "law", document_id="shared", tenant_id=SHARED)
    store.upsert_node(f"{key}next", "law", document_id="shared", tenant_id=SHARED)
    store.upsert_node(f"{key}secret-a", "law", document_id="doc-a", tenant_id="A")
    store.upsert_node(f"{key}own-b", "law", document_id="doc-b", tenant_id="B")
    store.upsert_edge(f"{key}law", "CITES", f"{key}secret-a", document_id="doc-a", tenant_id="A")
    store.upsert_edge(f"{key}own-b", "CITES", f"{key}law", document_id="doc-b", tenant_id="B")
    store.upsert_edge(f"{key}law", "CITES", f"{key}next", document_id="shared", tenant_id=SHARED)

    assert _keys(store.dependencies(f"{key}law", "CITES", tenant_id="A"), key) == [
        "next",
        "secret-a",
    ]
    assert _keys(store.dependencies(f"{key}law", "CITES", tenant_id="B"), key) == ["next"]
    assert _keys(store.dependencies(f"{key}law", "CITES"), key) == ["next"]
    assert _keys(store.dependencies(f"{key}own-b", "CITES", depth=5, tenant_id="B"), key) == [
        "law",
        "next",
    ]
    assert store.dependencies(f"{key}own-b", "CITES", tenant_id="A") == []

    # A foreign node behaves as a missing node, and shared edges stay shared.
    with pytest.raises(NodeNotFoundError):
        store.upsert_edge(f"{key}own-b", "CITES", f"{key}secret-a", document_id="d", tenant_id="B")
    with pytest.raises(NodeNotFoundError):
        store.upsert_edge(f"{key}law", "CITES", f"{key}secret-a", document_id="d", tenant_id=SHARED)


def test_own_copy_keeps_shared_links(store: MemgraphStore, key: str) -> None:
    store.upsert_node(f"{key}a", "law", document_id="shared", tenant_id=SHARED)
    store.upsert_node(f"{key}b", "law", document_id="shared", tenant_id=SHARED)
    store.upsert_edge(f"{key}a", "CITES", f"{key}b", document_id="shared", tenant_id=SHARED)
    store.upsert_node(f"{key}a", "law", document_id="own", tenant_id="A")
    store.upsert_node(f"{key}b", "law", document_id="own", tenant_id="A")
    found = store.dependencies(f"{key}a", "CITES", tenant_id="A")
    assert [(d.key, d.depth) for d in found] == [(f"{key}b", 1)]


def test_parallel_writers_make_one_node_and_one_edge(store: MemgraphStore, key: str) -> None:
    def write(_: int) -> None:
        with MemgraphStore(Settings()) as writer:
            for _attempt in range(10):
                writer.upsert_node(f"{key}a", "law", document_id="d", tenant_id="A")
                writer.upsert_node(f"{key}b", "law", document_id="d", tenant_id="A")
                writer.upsert_edge(f"{key}a", "REPEALS", f"{key}b", document_id="d", tenant_id="A")

    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(write, range(6)))

    cfg = Settings()
    with (
        GraphDatabase.driver(
            cfg.memgraph_url, auth=(cfg.memgraph_user, cfg.memgraph_password)
        ) as raw,
        raw.session() as session,
    ):
        nodes = session.run(
            "MATCH (n:Legal) WHERE n.key STARTS WITH $k RETURN count(n) AS c", k=key
        ).single()
        edges = session.run(
            "MATCH (n:Legal {key: $k})-[r]->() RETURN count(r) AS c", k=f"{key}a"
        ).single()
    assert nodes is not None
    assert edges is not None
    assert (nodes["c"], edges["c"]) == (2, 1)


def test_health_probe_and_wrong_password(monkeypatch: pytest.MonkeyPatch) -> None:
    probe_memgraph()
    monkeypatch.setenv("MEMGRAPH_PASSWORD", "wrong-password")
    with pytest.raises(GraphStoreError) as info:
        probe_memgraph()
    assert "wrong-password" not in str(info.value)

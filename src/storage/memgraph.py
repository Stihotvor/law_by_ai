"""Memgraph graph store adapter (official ``neo4j`` driver over Bolt).

One database holds all tenants. Every node and edge has a ``tenant`` property and
this module is the only guard (Community has no roles). The graph is derived data:
PostgreSQL stays the source of truth.

The async driver runs on a private event loop, so that every call has a hard
deadline: the sync driver cannot bound a server that stops answering.
"""

from __future__ import annotations

import asyncio
import logging
import math
import threading
import time
from collections.abc import Awaitable, Callable, Iterable, Sequence
from dataclasses import dataclass
from enum import StrEnum
from types import TracebackType
from typing import Any, Final, LiteralString, cast
from urllib.parse import urlsplit

from neo4j import AsyncDriver, AsyncGraphDatabase, AsyncManagedTransaction
from neo4j.exceptions import DriverError, Neo4jError, TransientError

from config.settings import Settings, get_settings
from core.net import is_loopback
from core.security.principal import PrincipalRequiredError
from core.security.tenant import (
    SHARED,
    SHARED_VALUE,
    Shared,
    get_current_tenant,
    validate_tenant_id,
)

_log = logging.getLogger(__name__)

__all__ = [
    "SHARED",
    "SHARED_VALUE",
    "Dependency",
    "Direction",
    "Edge",
    "GraphStoreError",
    "LawGraph",
    "MemgraphStore",
    "Node",
    "NodeNotFoundError",
    "Relationship",
    "Shared",
    "Subgraph",
]

# Longest node key: an ELI or a source id with an article path fits.
_MAX_KEY: Final = 512
# Longest document id: the ``legal_document.id`` column (String(64)).
_MAX_DOCUMENT_ID: Final = 64
# Traversal depth bound: the number of paths grows fast with depth.
_MAX_DEPTH: Final = 5
# Most rows of one dependency query, to bound the reply.
_MAX_LIMIT: Final = 500
# Most edges of one subgraph, to bound the reply: 500 nodes can hold far more.
_MAX_EDGES: Final = 2000
# Most nodes, and most edges, of one batch write. One transaction holds them in memory.
_MAX_BATCH: Final = 50_000
# Rows of one statement for links into a law. Memgraph holds the rows of a statement in
# memory, and a law can have more than 100,000 such links.
_INCOMING_ROWS: Final = 5_000
# Pause before a write that lost a race is tried again.
_RETRY_PAUSE_S: Final = 0.05
# Server messages of a lost write race that the driver does not retry itself.
_CONFLICTS: Final = ("conflicting transactions", "unique constraint")
_KINDS: Final = ("law", "article")


class Relationship(StrEnum):
    """Edge types of the legal graph."""

    CITES = "CITES"
    AMENDS = "AMENDS"
    PART_OF = "PART_OF"
    REPEALS = "REPEALS"


class Direction(StrEnum):
    """Which way a traversal follows the edges."""

    OUT = "out"
    IN = "in"


class GraphStoreError(RuntimeError):
    """A safe graph store failure (no URL, no password, no query, no data)."""

    def __init__(self, operation: str, message: str | None = None) -> None:
        super().__init__(message or f"memgraph {operation} failed")
        self.operation = operation


class NodeNotFoundError(GraphStoreError):
    """An edge endpoint does not exist or is not visible to the writer."""


@dataclass(frozen=True)
class Dependency:
    """One node of a traversal; ``depth`` is its distance from the start node."""

    key: str
    kind: str
    document_id: str
    depth: int


@dataclass(frozen=True)
class Node:
    """A node to write."""

    key: str
    kind: str


@dataclass(frozen=True)
class Edge:
    """A directed link between two node keys."""

    source_key: str
    relationship: Relationship
    target_key: str


@dataclass(frozen=True)
class LawGraph:
    """All nodes and outgoing edges of one law, from one document."""

    document_id: str
    nodes: tuple[Node, ...]
    edges: tuple[Edge, ...]


@dataclass(frozen=True)
class Subgraph:
    """The nodes around ``start`` and the edges between them.

    ``start`` is ``None`` when the start node is missing or not visible. ``truncated``
    says that a limit cut nodes or edges.
    """

    start: Dependency | None
    nodes: tuple[Dependency, ...]
    edges: tuple[Edge, ...]
    truncated: bool


# A node write matches on (tenant, key) only, so the last write sets the rest.
_UPSERT_NODE: Final = (
    "MERGE (n:Legal {tenant: $tenant, key: $key}) SET n.kind = $kind, n.document_id = $document_id"
)
_SCHEMA: Final[tuple[LiteralString, ...]] = (
    "CREATE INDEX ON :Legal(tenant, key)",
    "CREATE CONSTRAINT ON (n:Legal) ASSERT n.tenant, n.key IS UNIQUE",
    # Finds the nodes of one document, for its removal. Edges have no such index on purpose:
    # it takes about 300 MiB for 2 million edges, and a scan takes 1 to 2 s.
    "CREATE INDEX ON :Legal(document_id)",
)


def _edge_query(relationship: Relationship) -> str:
    # Each endpoint is the writer's own node, else the shared node.
    return (
        "MATCH (s:Legal {key: $source}) WHERE s.tenant IN $visible "
        "WITH s ORDER BY CASE WHEN s.tenant = $tenant THEN 0 ELSE 1 END LIMIT 1 "
        "MATCH (t:Legal {key: $target}) WHERE t.tenant IN $visible "
        "WITH s, t ORDER BY CASE WHEN t.tenant = $tenant THEN 0 ELSE 1 END LIMIT 1 "
        f"MERGE (s)-[r:{relationship.value} "
        "{tenant: $tenant, document_id: $document_id}]->(t) "
        "RETURN count(r) AS written"
    )


def _related_query(relationships: Sequence[Relationship], direction: Direction, depth: int) -> str:
    # Types, direction and depth cannot be parameters: the caller checks all three.
    types = "|".join(r.value for r in relationships)
    left, right = ("<-", "-") if direction is Direction.IN else ("-", "->")
    return (
        "MATCH (s:Legal {key: $key}) WHERE s.tenant IN $visible "
        f"MATCH (s){left}[path:{types} *BFS 1..{depth} "
        f"(e, n | e.tenant IN $visible AND n.tenant IN $visible)]{right}(t:Legal) "
        "WHERE t.key <> $key AND ($kind IS NULL OR t.kind = $kind) "
        "WITH t.key AS key, min(size(path)) AS depth, "
        "collect([t.tenant, t.kind, t.document_id]) AS copies "
        "RETURN key, depth, copies ORDER BY depth, key LIMIT $limit"
    )


_START: Final[LiteralString] = (
    "MATCH (s:Legal {key: $key}) WHERE s.tenant IN $visible "
    "WITH s.key AS key, 0 AS depth, collect([s.tenant, s.kind, s.document_id]) AS copies "
    "RETURN key, depth, copies"
)


def _edges_between_query(relationships: Sequence[Relationship]) -> str:
    types = "|".join(r.value for r in relationships)
    return (
        "UNWIND $visible AS tenant UNWIND $keys AS key "
        f"MATCH (s:Legal {{tenant: tenant, key: key}})-[r:{types}]->(t:Legal) "
        "WHERE r.tenant IN $visible AND t.tenant IN $visible AND t.key IN $keys "
        "RETURN DISTINCT s.key AS source, type(r) AS relationship, t.key AS target "
        "ORDER BY source, relationship, target LIMIT $limit"
    )


_WRITE_NODES: Final[LiteralString] = (
    "UNWIND $rows AS row MERGE (n:Legal {tenant: $tenant, key: row.key}) "
    "SET n.kind = row.kind, n.document_id = $document_id"
)


def _write_edges_query(relationship: Relationship) -> str:
    # The endpoint rule of _edge_query, for many rows. Returns the rows it wrote.
    return (
        "UNWIND $rows AS row "
        "OPTIONAL MATCH (own_s:Legal {tenant: $tenant, key: row.source}) "
        "OPTIONAL MATCH (shared_s:Legal {tenant: $shared, key: row.source}) "
        "OPTIONAL MATCH (own_t:Legal {tenant: $tenant, key: row.target}) "
        "OPTIONAL MATCH (shared_t:Legal {tenant: $shared, key: row.target}) "
        "WITH row, coalesce(own_s, shared_s) AS s, coalesce(own_t, shared_t) AS t "
        "WHERE s IS NOT NULL AND t IS NOT NULL "
        f"MERGE (s)-[r:{relationship.value} "
        "{tenant: $tenant, document_id: $document_id}]->(t) "
        "RETURN row.index AS written"
    )


# Links into a law, from many documents: each row has its tenant and document. The source is
# the node that this document wrote, the target is the own node, else the shared node.
def _write_incoming_query(relationship: Relationship) -> str:
    return (
        "UNWIND $rows AS row "
        "MATCH (s:Legal {tenant: row.tenant, key: row.source}) "
        "WHERE s.document_id = row.document_id "
        "OPTIONAL MATCH (own_t:Legal {tenant: row.tenant, key: row.target}) "
        "OPTIONAL MATCH (shared_t:Legal {tenant: $shared, key: row.target}) "
        "WITH row, s, coalesce(own_t, shared_t) AS t WHERE t IS NOT NULL "
        f"MERGE (s)-[r:{relationship.value} "
        "{tenant: row.tenant, document_id: row.document_id}]->(t)"
    )


_DOCUMENT_IDS: Final[tuple[LiteralString, ...]] = (
    "MATCH (n:Legal) RETURN DISTINCT n.document_id AS id",
    "MATCH ()-[r]->() RETURN DISTINCT r.document_id AS id",
)
_LINKS: Final = "CITES|AMENDS|REPEALS"
# The law node, then its articles. Two statements each, so that both use the index.
_DELETE_LAW: Final[tuple[LiteralString, ...]] = (
    "MATCH (n:Legal {tenant: $tenant, key: $law}) DETACH DELETE n",
    "MATCH (n:Legal {tenant: $tenant}) WHERE n.key STARTS WITH $articles DETACH DELETE n",
)
# Links of a tenant that end at the shared copy of a law. The tenant's own copy, when it
# has one, takes them over, and gives them back when it goes.
_DELETE_LINKS_TO_SHARED: Final[tuple[LiteralString, ...]] = (
    f"MATCH (t:Legal {{tenant: $shared, key: $law}})<-[r:{_LINKS} {{tenant: $tenant}}]-() DELETE r",
    "MATCH (t:Legal {tenant: $shared}) WHERE t.key STARTS WITH $articles "
    f"MATCH (t)<-[r:{_LINKS} {{tenant: $tenant}}]-() DELETE r",
)
_DELETE_DOCUMENT: Final[tuple[LiteralString, ...]] = (
    "MATCH ()-[r {document_id: $document_id}]->() DELETE r",
    "MATCH (n:Legal {document_id: $document_id}) DETACH DELETE n",
)


def _check_text(name: str, value: object, maximum: int) -> str:
    if not isinstance(value, str) or not 0 < len(value) <= maximum:
        raise ValueError(f"{name} must be a str of 1 to {maximum} characters")
    return value


def _check_int(name: str, value: object, maximum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= maximum:
        raise ValueError(f"{name} must be 1 to {maximum}")
    return value


def _check_kind(value: object) -> str:
    if value not in _KINDS:
        raise ValueError("kind must be law or article")
    return cast("str", value)


def _check_relationships(values: Iterable[str]) -> tuple[Relationship, ...]:
    kinds = tuple(dict.fromkeys(Relationship(value) for value in values))
    if not kinds:
        raise ValueError("at least one relationship is required")
    return kinds


def _check_batch(name: str, size: int) -> None:
    if size > _MAX_BATCH:
        raise ValueError(f"a batch holds at most {_MAX_BATCH} {name}")


def _write_tenant(tenant_id: str | Shared | None) -> str:
    if isinstance(tenant_id, Shared):
        return SHARED_VALUE
    tenant = tenant_id if tenant_id is not None else get_current_tenant()
    if tenant is None:
        raise PrincipalRequiredError("a tenant is required to write")
    return validate_tenant_id(tenant)


def _read_tenant(tenant_id: str | None) -> str | None:
    tenant = tenant_id if tenant_id is not None else get_current_tenant()
    return None if tenant is None else validate_tenant_id(tenant)


def _visible(tenant: str | None) -> list[str]:
    if tenant is None or tenant == SHARED_VALUE:
        return [SHARED_VALUE]
    return [tenant, SHARED_VALUE]


def _check_url(url: str, password: str, allow_plaintext: bool) -> None:
    parts = urlsplit(url)
    if parts.scheme not in ("bolt", "bolt+s") or not parts.hostname or "@" in parts.netloc:
        raise ValueError("unsupported Memgraph URL")
    plain = parts.scheme == "bolt" and password and not is_loopback(parts.hostname)
    if plain and not allow_plaintext:
        raise ValueError("a password needs bolt+s for a non-loopback host")


class MemgraphStore:
    """Sync adapter over one Memgraph database.

    Calls on one store run one at a time. It cannot be used inside a running
    event loop.
    """

    def __init__(self, settings: Settings | None = None, *, timeout: float | None = None) -> None:
        try:
            cfg = settings or get_settings()
            limit = cfg.memgraph_timeout if timeout is None else float(timeout)
            if not 0 < limit < math.inf:
                raise ValueError("timeout must be positive and finite")
            user, password = cfg.memgraph_user, cfg.memgraph_password
            if bool(user) != bool(password):
                raise ValueError("user and password go together")
            _check_url(cfg.memgraph_url, password, cfg.memgraph_allow_plaintext)
            self._timeout: float = limit
            self._driver: AsyncDriver = AsyncGraphDatabase.driver(
                cfg.memgraph_url,
                auth=(user, password) if user else None,
                connection_timeout=limit,
                connection_acquisition_timeout=limit,
                max_transaction_retry_time=limit,
            )
        except Exception:
            raise GraphStoreError("configure") from None
        self._runner = asyncio.Runner()
        self._lock = threading.Lock()
        self._closed = False

    def close(self) -> None:
        """Close the connections. Safe to call twice; never raises on a dead server."""
        if self._closed:
            return
        self._closed = True
        try:
            self._call("close", self._driver.close)
        except GraphStoreError as exc:
            _log.warning("%s", exc)
        finally:
            self._runner.close()

    def __enter__(self) -> MemgraphStore:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()

    def _call[T](self, operation: str, work: Callable[[], Awaitable[T]]) -> T:
        """Run ``work`` under the deadline and map every driver failure."""
        end = time.monotonic() + self._timeout

        async def bounded() -> T:
            async with asyncio.timeout(max(0.0, end - time.monotonic())):
                return await work()

        if not self._lock.acquire(timeout=self._timeout):
            raise GraphStoreError(operation, f"memgraph {operation} failed: TimeoutError")
        call = bounded()
        try:
            return self._runner.run(call)
        except (Neo4jError, DriverError, OSError, TimeoutError) as exc:
            name = type(exc).__name__
            raise GraphStoreError(operation, f"memgraph {operation} failed: {name}") from None
        finally:
            call.close()  # no-op after a run; the runner refused it otherwise
            self._lock.release()

    async def _write[T](self, work: Callable[[AsyncManagedTransaction], Awaitable[T]]) -> T:
        """One managed write transaction, tried again after a lost race until the deadline."""
        while True:
            try:
                async with self._driver.session() as session:
                    return await session.execute_write(work)
            except Neo4jError as exc:
                if not any(text in str(exc.message).lower() for text in _CONFLICTS):
                    raise
            await asyncio.sleep(_RETRY_PAUSE_S)

    async def _read[T](self, work: Callable[[AsyncManagedTransaction], Awaitable[T]]) -> T:
        async with self._driver.session() as session:
            return await session.execute_read(work)

    def ping(self) -> None:
        """Log in and run ``RETURN 1``."""

        async def work() -> None:
            async with self._driver.session() as session:
                await (await session.run("RETURN 1")).consume()

        self._call("ping", work)

    def ensure_schema(self) -> None:
        """Create the indexes and the unique constraint. Safe to call again.

        Memgraph refuses this while other queries run, so it tries again until the deadline.
        """

        async def work() -> None:
            # Auto-commit: Memgraph refuses these inside a transaction.
            async with self._driver.session() as session:
                for statement in _SCHEMA:
                    while True:
                        try:
                            await (await session.run(statement)).consume()
                            break
                        except TransientError:
                            await asyncio.sleep(_RETRY_PAUSE_S)

        self._call("ensure_schema", work)

    def upsert_node(
        self,
        key: str,
        kind: str,
        *,
        document_id: str,
        tenant_id: str | Shared | None = None,
    ) -> None:
        """Create or update the node ``(tenant, key)``."""
        params = {
            "key": _check_text("key", key, _MAX_KEY),
            "kind": _check_kind(kind),
            "document_id": _check_text("document_id", document_id, _MAX_DOCUMENT_ID),
            "tenant": _write_tenant(tenant_id),
        }

        async def work(tx: AsyncManagedTransaction) -> None:
            await (await tx.run(_UPSERT_NODE, params)).consume()

        self._call("upsert_node", lambda: self._write(work))

    def upsert_edge(
        self,
        source_key: str,
        relationship: str,
        target_key: str,
        *,
        document_id: str,
        tenant_id: str | Shared | None = None,
    ) -> None:
        """Create the edge. A shared edge connects shared nodes only.

        Raises:
            NodeNotFoundError: an endpoint is missing or belongs to another tenant.
        """
        kind = Relationship(relationship)
        tenant = _write_tenant(tenant_id)
        params = {
            "source": _check_text("source_key", source_key, _MAX_KEY),
            "target": _check_text("target_key", target_key, _MAX_KEY),
            "document_id": _check_text("document_id", document_id, _MAX_DOCUMENT_ID),
            "tenant": tenant,
            "visible": _visible(tenant),
        }
        query = cast("LiteralString", _edge_query(kind))

        async def work(tx: AsyncManagedTransaction) -> int:
            record = await (await tx.run(query, params)).single()
            return 0 if record is None else int(record["written"])

        if not self._call("upsert_edge", lambda: self._write(work)):
            raise NodeNotFoundError("upsert_edge", "memgraph upsert_edge failed: node not found")

    def write_batch(
        self,
        nodes: Sequence[Node],
        edges: Sequence[Edge],
        *,
        document_id: str,
        tenant_id: str | Shared | None = None,
    ) -> list[Edge]:
        """Write the nodes, then the edges, of one document in one transaction.

        Returns the edges that were not written because an endpoint is missing or
        belongs to another tenant (the rule of :meth:`upsert_edge`).
        """
        _check_batch("nodes", len(nodes))
        _check_batch("edges", len(edges))
        base = {
            "document_id": _check_text("document_id", document_id, _MAX_DOCUMENT_ID),
            "tenant": _write_tenant(tenant_id),
            "shared": SHARED_VALUE,
        }
        node_rows = [
            {"key": _check_text("key", n.key, _MAX_KEY), "kind": _check_kind(n.kind)} for n in nodes
        ]
        edge_rows = _edge_rows(edges)

        async def work(tx: AsyncManagedTransaction) -> set[int]:
            if node_rows:
                await (await tx.run(_WRITE_NODES, {**base, "rows": node_rows})).consume()
            return await _write_edges(tx, edge_rows, base)

        written = self._call("write_batch", lambda: self._write(work))
        return [edge for index, edge in enumerate(edges) if index not in written]

    def replace_law(
        self,
        law_key: str,
        law: LawGraph | None,
        incoming: Iterable[tuple[str | Shared, str, Edge]],
        *,
        tenant_id: str | Shared,
    ) -> None:
        """Replace one law of one tenant and all links into it, in one transaction.

        ``None`` removes the law. *incoming* holds the links of other documents that can
        end at this law, as (tenant, document id, edge). A link whose source or target is
        not in the graph is left out. After the call the graph is the same as when the
        laws had been written in any other order.
        """
        nodes = () if law is None else law.nodes
        edges = () if law is None else law.edges
        _check_batch("nodes", len(nodes))
        _check_batch("edges", len(edges))
        tenant = _write_tenant(tenant_id)
        key = _check_text("law_key", law_key, _MAX_KEY)
        where = {"tenant": tenant, "shared": SHARED_VALUE, "law": key, "articles": f"{key}#"}
        base = {"tenant": tenant, "shared": SHARED_VALUE}
        if law is not None:
            base["document_id"] = _check_text("document_id", law.document_id, _MAX_DOCUMENT_ID)
        node_rows = [{"key": _check_text("key", n.key, _MAX_KEY), "kind": n.kind} for n in nodes]
        edge_rows = _edge_rows(edges)
        incoming_rows = _incoming_rows(incoming)

        async def work(tx: AsyncManagedTransaction) -> None:
            shared_links = () if tenant == SHARED_VALUE else _DELETE_LINKS_TO_SHARED
            for statement in (*_DELETE_LAW, *shared_links):
                await (await tx.run(statement, where)).consume()
            if node_rows:
                await (await tx.run(_WRITE_NODES, {**base, "rows": node_rows})).consume()
            await _write_edges(tx, edge_rows, base)
            for relationship, rows in incoming_rows.items():
                query = cast("LiteralString", _write_incoming_query(relationship))
                for start in range(0, len(rows), _INCOMING_ROWS):
                    part = rows[start : start + _INCOMING_ROWS]
                    await (await tx.run(query, {"rows": part, "shared": SHARED_VALUE})).consume()

        self._call("replace_law", lambda: self._write(work))

    def remove_document(self, document_id: str) -> None:
        """Remove every node and edge of one document. Safe to call again."""
        params = {"document_id": _check_text("document_id", document_id, _MAX_DOCUMENT_ID)}

        async def work(tx: AsyncManagedTransaction) -> None:
            for statement in _DELETE_DOCUMENT:
                await (await tx.run(statement, params)).consume()

        self._call("remove_document", lambda: self._write(work))

    def keys_of_document(self, document_id: str) -> list[tuple[str, str]]:
        """``(tenant, key)`` of every node of one document, of all tenants (for jobs)."""
        params = {"document_id": _check_text("document_id", document_id, _MAX_DOCUMENT_ID)}

        async def work(tx: AsyncManagedTransaction) -> list[dict[str, Any]]:
            query = (
                "MATCH (n:Legal {document_id: $document_id}) "
                "RETURN n.tenant AS tenant, n.key AS key"
            )
            return await (await tx.run(query, params)).data()

        rows = self._call("keys_of_document", lambda: self._read(work))
        return [(row["tenant"], row["key"]) for row in rows]

    def document_ids(self) -> set[str]:
        """Ids of all documents with data in the graph, of all tenants (for jobs)."""

        async def work(tx: AsyncManagedTransaction) -> set[str]:
            found: set[str] = set()
            for query in _DOCUMENT_IDS:
                rows = await (await tx.run(query)).data()
                found.update(row["id"] for row in rows)
            return found

        return self._call("document_ids", lambda: self._read(work))

    def dependencies(
        self,
        key: str,
        relationship: str,
        *,
        depth: int = 1,
        limit: int = 100,
        tenant_id: str | None = None,
    ) -> list[Dependency]:
        """Nodes reached from ``key`` by outgoing edges of one type, nearest first."""
        kind = Relationship(relationship)
        hops = _check_int("depth", depth, _MAX_DEPTH)
        rows = _check_int("limit", limit, _MAX_LIMIT)
        tenant = _read_tenant(tenant_id)
        params = {
            "key": _check_text("key", key, _MAX_KEY),
            "visible": _visible(tenant),
            "kind": None,
            "limit": rows,
        }
        query = cast("LiteralString", _related_query([kind], Direction.OUT, hops))

        async def work(tx: AsyncManagedTransaction) -> list[dict[str, Any]]:
            return await (await tx.run(query, params)).data()

        found = self._call("dependencies", lambda: self._read(work))
        return [_dependency(row, tenant) for row in found]

    def related(
        self,
        key: str,
        relationships: Iterable[str],
        *,
        direction: Direction = Direction.OUT,
        depth: int = 1,
        limit: int = 100,
        kind: str | None = None,
        tenant_id: str | None = None,
    ) -> Subgraph:
        """Nodes reached from ``key`` by edges of the given types, nearest first.

        ``Direction.IN`` follows incoming edges ("which nodes point to ``key``").
        ``kind`` filters the returned nodes, not the nodes on the way.
        """
        types = _check_relationships(relationships)
        way = Direction(direction)
        hops = _check_int("depth", depth, _MAX_DEPTH)
        rows = _check_int("limit", limit, _MAX_LIMIT)
        tenant = _read_tenant(tenant_id)
        visible = _visible(tenant)
        params = {
            "key": _check_text("key", key, _MAX_KEY),
            "visible": visible,
            "kind": None if kind is None else _check_kind(kind),
            # One more row than asked for shows that the limit cut the result.
            "limit": rows + 1,
        }
        node_query = cast("LiteralString", _related_query(types, way, hops))
        edge_query = cast("LiteralString", _edges_between_query(types))

        async def work(tx: AsyncManagedTransaction) -> Subgraph:
            start = await (await tx.run(_START, params)).data()
            found = await (await tx.run(node_query, params)).data()
            keys = [key, *(row["key"] for row in found[:rows])]
            edges = await (
                await tx.run(
                    edge_query, {"keys": keys, "visible": visible, "limit": _MAX_EDGES + 1}
                )
            ).data()
            return Subgraph(
                start=_dependency(start[0], tenant) if start else None,
                nodes=tuple(_dependency(row, tenant) for row in found[:rows]),
                edges=tuple(
                    Edge(e["source"], Relationship(e["relationship"]), e["target"])
                    for e in edges[:_MAX_EDGES]
                ),
                truncated=len(found) > rows or len(edges) > _MAX_EDGES,
            )

        return self._call("related", lambda: self._read(work))


def _incoming_rows(
    incoming: Iterable[tuple[str | Shared, str, Edge]],
) -> dict[Relationship, list[dict[str, Any]]]:
    rows: dict[Relationship, list[dict[str, Any]]] = {}
    for tenant, document_id, edge in incoming:
        for relationship, checked in _edge_rows([edge]).items():
            owner = {
                "tenant": _write_tenant(tenant),
                "document_id": _check_text("document_id", document_id, _MAX_DOCUMENT_ID),
            }
            rows.setdefault(relationship, []).append(checked[0] | owner)
    return rows


def _edge_rows(edges: Sequence[Edge]) -> dict[Relationship, list[dict[str, Any]]]:
    """Checked edge rows by type: the type cannot be a query parameter."""
    rows: dict[Relationship, list[dict[str, Any]]] = {}
    for index, edge in enumerate(edges):
        rows.setdefault(Relationship(edge.relationship), []).append(
            {
                "index": index,
                "source": _check_text("source_key", edge.source_key, _MAX_KEY),
                "target": _check_text("target_key", edge.target_key, _MAX_KEY),
            }
        )
    return rows


async def _write_edges(
    tx: AsyncManagedTransaction,
    rows: dict[Relationship, list[dict[str, Any]]],
    params: dict[str, Any],
) -> set[int]:
    """Write the edges of each type; return the indexes of the written ones."""
    written: set[int] = set()
    for relationship, items in rows.items():
        query = cast("LiteralString", _write_edges_query(relationship))
        found = await (await tx.run(query, {**params, "rows": items})).data()
        written.update(row["written"] for row in found)
    return written


def _dependency(row: dict[str, Any], tenant: str | None) -> Dependency:
    # One key can have an own and a shared copy: the own copy wins.
    copies = sorted(row["copies"], key=lambda copy: copy[0] != tenant)
    _, kind, document_id = copies[0]
    return Dependency(key=row["key"], kind=kind, document_id=document_id, depth=row["depth"])

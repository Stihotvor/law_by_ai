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
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from enum import StrEnum
from types import TracebackType
from typing import Any, Final, LiteralString, cast
from urllib.parse import urlsplit

from neo4j import AsyncDriver, AsyncGraphDatabase, AsyncManagedTransaction
from neo4j.exceptions import DriverError, Neo4jError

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
    "GraphStoreError",
    "MemgraphStore",
    "NodeNotFoundError",
    "Relationship",
    "Shared",
]

# Longest node key: an ELI or a source id with an article path fits.
_MAX_KEY: Final = 512
# Longest document id: the ``legal_document.id`` column (String(64)).
_MAX_DOCUMENT_ID: Final = 64
# Traversal depth bound: the number of paths grows fast with depth.
_MAX_DEPTH: Final = 5
# Most rows of one dependency query, to bound the reply.
_MAX_LIMIT: Final = 500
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


class GraphStoreError(RuntimeError):
    """A safe graph store failure (no URL, no password, no query, no data)."""

    def __init__(self, operation: str, message: str | None = None) -> None:
        super().__init__(message or f"memgraph {operation} failed")
        self.operation = operation


class NodeNotFoundError(GraphStoreError):
    """An edge endpoint does not exist or is not visible to the writer."""


@dataclass(frozen=True)
class Dependency:
    """One node that the start node depends on."""

    key: str
    kind: str
    document_id: str
    depth: int


# A node write matches on (tenant, key) only, so the last write sets the rest.
_UPSERT_NODE: Final = (
    "MERGE (n:Legal {tenant: $tenant, key: $key}) SET n.kind = $kind, n.document_id = $document_id"
)
_SCHEMA: Final[tuple[LiteralString, ...]] = (
    "CREATE INDEX ON :Legal(tenant, key)",
    "CREATE CONSTRAINT ON (n:Legal) ASSERT n.tenant, n.key IS UNIQUE",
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


def _dependency_query(relationship: Relationship, depth: int) -> str:
    # The type and the depth cannot be parameters: both are checked by the caller.
    return (
        "MATCH (s:Legal {key: $key}) WHERE s.tenant IN $visible "
        f"MATCH (s)-[path:{relationship.value} *BFS 1..{depth} "
        "(e, n | e.tenant IN $visible AND n.tenant IN $visible)]->(t:Legal) "
        "WHERE t.key <> $key "
        "WITH t.key AS key, min(size(path)) AS depth, "
        "collect([t.tenant, t.kind, t.document_id]) AS copies "
        "RETURN key, depth, copies ORDER BY depth, key LIMIT $limit"
    )


def _check_text(name: str, value: object, maximum: int) -> str:
    if not isinstance(value, str) or not 0 < len(value) <= maximum:
        raise ValueError(f"{name} must be a str of 1 to {maximum} characters")
    return value


def _check_int(name: str, value: object, maximum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= maximum:
        raise ValueError(f"{name} must be 1 to {maximum}")
    return value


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

    def ping(self) -> None:
        """Log in and run ``RETURN 1``."""

        async def work() -> None:
            async with self._driver.session() as session:
                await (await session.run("RETURN 1")).consume()

        self._call("ping", work)

    def ensure_schema(self) -> None:
        """Create the index and the unique constraint. Safe to call again."""

        async def work() -> None:
            # Auto-commit: Memgraph refuses these inside a transaction.
            async with self._driver.session() as session:
                for statement in _SCHEMA:
                    await (await session.run(statement)).consume()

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
        if kind not in _KINDS:
            raise ValueError("kind must be law or article")
        params = {
            "key": _check_text("key", key, _MAX_KEY),
            "kind": kind,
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
            "limit": rows,
        }
        query = cast("LiteralString", _dependency_query(kind, hops))

        async def work(tx: AsyncManagedTransaction) -> list[dict[str, Any]]:
            return await (await tx.run(query, params)).data()

        async def read() -> list[dict[str, Any]]:
            async with self._driver.session() as session:
                return await session.execute_read(work)

        return [_dependency(row, tenant) for row in self._call("dependencies", read)]


def _dependency(row: dict[str, Any], tenant: str | None) -> Dependency:
    # One key can have an own and a shared copy: the own copy wins.
    copies = sorted(row["copies"], key=lambda copy: copy[0] != tenant)
    _, kind, document_id = copies[0]
    return Dependency(key=row["key"], kind=kind, document_id=document_id, depth=row["depth"])

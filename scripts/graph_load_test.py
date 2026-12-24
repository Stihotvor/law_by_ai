"""Load a graph of the planned corpus into an empty Memgraph and measure its memory.

    python scripts/graph_load_test.py [--laws 50000] [--links 1550000]

Use a Memgraph that holds nothing else: the script stops when it finds data. It reads
``MEMGRAPH_*`` from the environment like the application. The data is synthetic, and the
same for the same arguments. The start of the container, the assumptions and the results
are in ``docs/evals/graph-memory.md``.
"""

from __future__ import annotations

import argparse
import bisect
import hashlib
import itertools
import struct
import sys
import time
import uuid
from collections.abc import Callable, Iterable, Iterator
from typing import Any, LiteralString

from neo4j import Driver, GraphDatabase

from config.settings import Settings
from storage.memgraph import (
    SHARED,
    SHARED_VALUE,
    Direction,
    Edge,
    LawGraph,
    MemgraphStore,
    Node,
    Relationship,
)

ARTICLES = 9  # mean articles of a law, so a law has 10 nodes
BATCH = 20_000
LINKS = ("CITES", "AMENDS", "REPEALS")
_NODES: LiteralString = (
    "UNWIND $rows AS r CREATE (:Legal {tenant: $tenant, key: r[0], kind: r[1], document_id: r[2]})"
)
_EDGES: dict[str, LiteralString] = {
    "PART_OF": "UNWIND $rows AS r MATCH (s:Legal {tenant: $tenant, key: r[0]}) "
    "MATCH (t:Legal {tenant: $tenant, key: r[1]}) "
    "CREATE (s)-[:PART_OF {tenant: $tenant, document_id: r[2]}]->(t)",
    "CITES": "UNWIND $rows AS r MATCH (s:Legal {tenant: $tenant, key: r[0]}) "
    "MATCH (t:Legal {tenant: $tenant, key: r[1]}) "
    "CREATE (s)-[:CITES {tenant: $tenant, document_id: r[2]}]->(t)",
    "AMENDS": "UNWIND $rows AS r MATCH (s:Legal {tenant: $tenant, key: r[0]}) "
    "MATCH (t:Legal {tenant: $tenant, key: r[1]}) "
    "CREATE (s)-[:AMENDS {tenant: $tenant, document_id: r[2]}]->(t)",
    "REPEALS": "UNWIND $rows AS r MATCH (s:Legal {tenant: $tenant, key: r[0]}) "
    "MATCH (t:Legal {tenant: $tenant, key: r[1]}) "
    "CREATE (s)-[:REPEALS {tenant: $tenant, document_id: r[2]}]->(t)",
}


def law(n: int) -> str:
    """Key of law number *n*: 1,500 laws a year."""
    return f"DU/{1960 + n // 1500}/{n % 1500 + 1}"


def article(n: int, number: int) -> str:
    return f"{law(n)}#art-{number + 1}"


def document(n: int) -> str:
    return str(uuid.UUID(int=n))


def nodes(laws: int) -> Iterator[tuple[str, str, str]]:
    for n in range(laws):
        yield law(n), "law", document(n)
        for number in range(ARTICLES):
            yield article(n, number), "article", document(n)


def parts(laws: int) -> Iterator[tuple[str, str, str]]:
    for n in range(laws):
        for number in range(ARTICLES):
            yield article(n, number), law(n), document(n)


def numbers() -> Iterator[tuple[int, int, int, int]]:
    """Endless repeatable numbers of 64 bits, four at a time."""
    for n in itertools.count():
        yield struct.unpack("<4Q", hashlib.sha256(str(n).encode()).digest())


def links(laws: int, count: int) -> dict[str, list[tuple[str, str, str]]]:
    """Distinct links between laws. Few laws get most of them (Zipf, exponent 1)."""
    weights = list(itertools.accumulate(1 / (n + 1) for n in range(laws)))
    seen: set[tuple[str, str]] = set()
    rows: dict[str, list[tuple[str, str, str]]] = {kind: [] for kind in LINKS}
    for where, who, what, kind in numbers():
        if len(seen) == count:
            break
        target = min(bisect.bisect(weights, where / 2**64 * weights[-1]), laws - 1)
        source, number = who % laws, what % ARTICLES
        # Half of the links are between two laws, half between two articles.
        pair = (
            (law(source), law(target))
            if kind & 1
            else (article(source, number), article(target, (what >> 32) % ARTICLES))
        )
        if source != target and pair not in seen:
            seen.add(pair)
            share = (kind >> 1) % 100
            name = "CITES" if share < 85 else "AMENDS" if share < 98 else "REPEALS"
            rows[name].append((*pair, document(source)))
    return rows


def report(driver: Driver, step: str, seconds: float) -> None:
    """Print the memory of Memgraph after one step."""
    info = {row["storage info"]: row["value"] for row in run(driver, "SHOW STORAGE INFO")}
    print(
        f"{step:<36}{seconds:>8.2f} s  resident={info['memory_res']}  "
        f"peak={info['peak_memory_res']}  tracked={info['memory_tracked']}",
        flush=True,
    )


def run(driver: Driver, query: LiteralString, **params: Any) -> list[dict[str, Any]]:
    with driver.session() as session:
        return session.run(query, params).data()


def load(driver: Driver, query: LiteralString, rows: Iterable[tuple[str, str, str]]) -> None:
    for batch in itertools.batched(rows, BATCH, strict=False):
        run(driver, query, rows=[list(row) for row in batch], tenant=SHARED_VALUE)


def main() -> int:
    parser = argparse.ArgumentParser(description="Memory of Memgraph with the planned corpus")
    parser.add_argument("--laws", type=int, default=50_000)
    parser.add_argument("--links", type=int, default=1_550_000)
    args = parser.parse_args()
    cfg = Settings()
    auth = (cfg.memgraph_user, cfg.memgraph_password)
    with (
        GraphDatabase.driver(cfg.memgraph_url, auth=auth) as driver,
        MemgraphStore(cfg, timeout=600) as store,
    ):
        if run(driver, "MATCH (n) RETURN n LIMIT 1"):
            print("Memgraph is not empty", file=sys.stderr)
            return 2

        def step(name: str, work: Callable[[], object]) -> None:
            start = time.monotonic()
            work()
            report(driver, name, time.monotonic() - start)

        rows = links(args.laws, args.links)
        step("idle, with indexes", store.ensure_schema)
        step("load nodes", lambda: load(driver, _NODES, nodes(args.laws)))
        step("load PART_OF", lambda: load(driver, _EDGES["PART_OF"], parts(args.laws)))
        for kind in LINKS:
            step(f"load {kind}", lambda k=kind: load(driver, _EDGES[k], rows[k]))
        nodes_found = run(driver, "MATCH (n) RETURN count(n) AS n")[0]["n"]
        edges_found = run(driver, "MATCH ()-[r]->() RETURN count(r) AS n")[0]["n"]
        print(f"loaded {nodes_found} nodes and {edges_found} edges")
        hub = law(0)
        for depth in (1, 2, 3, 5):
            for way in (Direction.OUT, Direction.IN):
                step(
                    f"most cited law, {way.value}, depth {depth}",
                    lambda w=way, d=depth: store.related(
                        hub, LINKS, direction=w, depth=d, limit=500
                    ),
                )
        step("snapshot", lambda: run(driver, "CREATE SNAPSHOT"))
        own = {hub, *(article(0, n) for n in range(ARTICLES))}
        incoming = [
            (SHARED, doc, Edge(source, Relationship(kind), target))
            for kind in LINKS
            for source, target, doc in rows[kind]
            if target in own
        ]
        graph = LawGraph(
            document(0),
            (Node(hub, "law"), *(Node(article(0, n), "article") for n in range(ARTICLES))),
            tuple(Edge(article(0, n), Relationship.PART_OF, hub) for n in range(ARTICLES)),
        )
        step(
            f"publish it again, {len(incoming)} links",
            lambda: store.replace_law(hub, graph, incoming, tenant_id=SHARED),
        )
        step("snapshot", lambda: run(driver, "CREATE SNAPSHOT"))
    return 0


if __name__ == "__main__":
    sys.exit(main())

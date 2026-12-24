"""Load a synthetic legal graph into a throwaway Memgraph and measure its memory.

The script starts its own container (the image of docker-compose.yml, the same
hardening and one CPU), loads the graph, runs the dependency queries of
``MemgraphStore``, rewrites the nodes, takes a snapshot and restarts. It prints
one JSON report and removes the container and its volume. It needs Docker.

The graph is synthetic. Read the assumptions in docs/design/memgraph-limit/.

Usage: .venv/bin/python scripts/memgraph_load_test.py --laws 50000 --limit-mb 8192
"""

# ruff: noqa: S108, S311, S603, S607 - a local tool: docker, tmpfs, seeded random data

from __future__ import annotations

import argparse
import contextlib
import json
import os
import random
import re
import subprocess  # nosec B404
import sys
import threading
import time
import uuid
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from itertools import batched
from pathlib import Path
from typing import Any

from neo4j import GraphDatabase, Session

from config.settings import Settings
from core.security.tenant import SHARED_VALUE
from storage.memgraph import GraphStoreError, MemgraphStore

NAME = "memgraph-load-test"
USER, PASSWORD = "loadtest", "loadtest-local-only"
BATCH = 5000
MIB = 1024 * 1024
COMPOSE = Path(__file__).resolve().parents[1] / "docker" / "docker-compose.yml"


def docker(*args: str) -> str:
    return subprocess.run(("docker", *args), check=True, capture_output=True, text=True).stdout  # nosec B603


def image() -> str:
    found = re.search(r"image: (memgraph/memgraph:\S+)", COMPOSE.read_text())
    if found is None:
        sys.exit("no memgraph image in docker-compose.yml")
    return found[1]


def start(limit_mb: int, server_limit_mb: int | None = None) -> str:
    """Start the container and return the Bolt URL."""
    docker(
        "run", "-d", "--name", NAME, "--user", "101:103", "--read-only",
        "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
        "--tmpfs", "/tmp", "--tmpfs", "/var/log/memgraph:uid=101,gid=103",  # nosec B108
        "-v", f"{NAME}:/var/lib/memgraph",
        "--memory", f"{limit_mb}m", "--memory-swap", f"{limit_mb}m", "--cpus", "1.0",
        "-e", f"MEMGRAPH_USER={USER}", "-e", f"MEMGRAPH_PASSWORD={PASSWORD}",
        "-p", "127.0.0.1:17687:7687",
        image(), f"--memory-limit={server_limit_mb or limit_mb}", "--telemetry-enabled=false",
    )  # fmt: skip
    return "bolt://127.0.0.1:17687"


def wait_ready(url: str, seconds: float = 600) -> float:
    began = time.monotonic()
    while time.monotonic() - began < seconds:
        try:
            with GraphDatabase.driver(url, auth=(USER, PASSWORD)) as driver:
                driver.execute_query("RETURN 1")
            return time.monotonic() - began
        except Exception:
            time.sleep(0.5)
    sys.exit("memgraph did not start")


class Sampler:
    """Peak of the container memory, as ``docker stats`` counts it (no inactive file cache)."""

    def __init__(self) -> None:
        self.peak = 0.0
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    @staticmethod
    def read() -> float:
        out = docker(
            "exec", NAME, "sh", "-c",
            "cd /sys/fs/cgroup; if [ -f memory.current ]; then cat memory.current memory.stat; "
            "else cat memory/memory.usage_in_bytes memory/memory.stat; fi",
        ).split("\n")  # fmt: skip
        stat = dict(line.split() for line in out[1:] if line)
        inactive = int(stat.get("total_inactive_file", stat.get("inactive_file", 0)))
        return (int(out[0]) - inactive) / MIB

    def _run(self) -> None:
        while not self._stop.is_set():
            # A read fails while the container restarts.
            with contextlib.suppress(subprocess.CalledProcessError, ValueError):
                self.peak = max(self.peak, self.read())
            self._stop.wait(0.2)

    def __enter__(self) -> Sampler:
        self._thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        self._stop.set()
        self._thread.join()


def storage_info(url: str) -> dict[str, str]:
    with (
        GraphDatabase.driver(url, auth=(USER, PASSWORD)) as driver,
        driver.session() as session,
    ):
        rows = {r["storage info"]: r["value"] for r in session.run("SHOW STORAGE INFO")}
    keys = ("memory_res", "memory_tracked", "disk_usage")
    return {key: rows[key] for key in keys if key in rows}


def law_key(i: int) -> str:
    return f"DU/{1918 + i % 109}/{i}"


def doc_id(i: int) -> str:
    return str(uuid.UUID(int=i + 1))


class Graph:
    """Deterministic synthetic graph: laws, their articles and the four edge types."""

    def __init__(self, laws: int, articles: int, cites: float, seed: int = 1) -> None:
        self.laws, self.articles, self.cites, self.seed = laws, articles, cites, seed

    def article_key(self, law: int, article: int) -> str:
        return f"{law_key(law)}/art/{article}"

    def popular(self, rng: random.Random) -> int:
        # Skewed: a few codes receive most of the citations.
        return int(self.laws * rng.random() ** 3)

    def nodes(self) -> Iterator[dict[str, str]]:
        for law in range(self.laws):
            yield {"key": law_key(law), "kind": "law", "d": doc_id(law)}
            for art in range(self.articles):
                yield {"key": self.article_key(law, art), "kind": "article", "d": doc_id(law)}

    def edges(self, relationship: str) -> Iterator[dict[str, str]]:
        rng = random.Random(f"{self.seed}-{relationship}")  # nosec B311
        for law in range(self.laws):
            doc = doc_id(law)
            if relationship == "PART_OF":
                for art in range(self.articles):
                    yield {"s": self.article_key(law, art), "t": law_key(law), "d": doc}
            elif relationship == "CITES":
                for art in range(self.articles):
                    count = int(self.cites) + (rng.random() < self.cites % 1)
                    # One article in 1000 is a long list of references.
                    if rng.random() < 0.001:
                        count = 200
                    for _ in range(count):
                        target = self.article_key(self.popular(rng), rng.randrange(self.articles))
                        yield {"s": self.article_key(law, art), "t": target, "d": doc}
            else:
                # AMENDS: two per law on average. One law in 1000 amends 500 laws.
                if relationship == "AMENDS":
                    count = 500 if law % 1000 == 0 else rng.randrange(0, 4)
                else:
                    count = int(rng.random() < 0.3)
                for _ in range(count):
                    yield {"s": law_key(law), "t": law_key(self.popular(rng)), "d": doc}


def run_batches(session: Session, query: str, rows: Iterator[dict[str, str]]) -> int:
    total = 0
    for chunk in batched(rows, BATCH, strict=False):
        session.run(query, rows=list(chunk)).consume()  # type: ignore[arg-type]
        total += len(chunk)
    return total


def load(url: str, graph: Graph) -> dict[str, int]:
    with (
        GraphDatabase.driver(url, auth=(USER, PASSWORD)) as driver,
        driver.session() as session,
    ):
        counts = {
            "nodes": run_batches(
                session,
                "UNWIND $rows AS r CREATE (:Legal "
                f"{{tenant: '{SHARED_VALUE}', key: r.key, kind: r.kind, document_id: r.d}})",
                graph.nodes(),
            )
        }
        for name in ("PART_OF", "CITES", "AMENDS", "REPEALS"):
            counts[name] = run_batches(
                session,
                f"UNWIND $rows AS r MATCH (s:Legal {{tenant: '{SHARED_VALUE}', key: r.s}}) "
                f"MATCH (t:Legal {{tenant: '{SHARED_VALUE}', key: r.t}}) "
                f"CREATE (s)-[:{name} {{tenant: '{SHARED_VALUE}', document_id: r.d}}]->(t)",
                graph.edges(name),
            )
        stored = session.run("MATCH ()-[r]->() RETURN count(r)").single()
        if stored is None or stored[0] != sum(counts.values()) - counts["nodes"]:
            sys.exit("not every edge was stored")
    return counts


def rewrite(url: str, graph: Graph) -> None:
    """Write every node again with the upsert shape, as a re-sync from PostgreSQL does."""
    with (
        GraphDatabase.driver(url, auth=(USER, PASSWORD)) as driver,
        driver.session() as session,
    ):
        run_batches(
            session,
            f"UNWIND $rows AS r MERGE (n:Legal {{tenant: '{SHARED_VALUE}', key: r.key}}) "
            "SET n.kind = r.kind, n.document_id = r.d",
            graph.nodes(),
        )


def queries(settings: Settings, graph: Graph, count: int, threads: int) -> dict[str, Any]:
    """Depth 5 dependency queries with the largest page, on random and on hub nodes."""

    def work(worker: int) -> list[tuple[float, int]]:
        rng = random.Random(worker)  # nosec B311
        done: list[tuple[float, int]] = []
        with MemgraphStore(settings, timeout=60) as store:
            for n in range(count // threads):
                kind = ("CITES", "AMENDS", "PART_OF")[n % 3]
                law = rng.randrange(graph.laws)
                if kind == "AMENDS" and n % 2:
                    law = law // 1000 * 1000  # an amending hub
                key = (
                    law_key(law)
                    if kind == "AMENDS"
                    else graph.article_key(law, rng.randrange(graph.articles))
                )
                began = time.monotonic()
                try:
                    rows = len(store.dependencies(key, kind, depth=5, limit=500))
                except GraphStoreError:
                    rows = -1
                done.append((time.monotonic() - began, rows))
        return done

    with ThreadPoolExecutor(threads) as pool:
        results = [r for part in pool.map(work, range(threads)) for r in part]
    if not any(rows > 0 for _, rows in results):
        sys.exit("no dependency query returned a row")
    times = sorted(t for t, _ in results)
    return {
        "count": len(results),
        "failed": sum(rows < 0 for _, rows in results),
        "max_rows": max(rows for _, rows in results),
        "p95_s": round(times[int(len(times) * 0.95) - 1], 3),
        "max_s": round(times[-1], 3),
    }


def measure(report: dict[str, Any], name: str, url: str, work: Any) -> None:
    began = time.monotonic()
    with Sampler() as sampler:
        extra = work()
    report[name] = {
        "seconds": round(time.monotonic() - began, 1),
        "peak_mib": round(sampler.peak),
        "after_mib": round(Sampler.read()),
        **storage_info(url),
        **(extra or {}),
    }
    print(name, json.dumps(report[name]), file=sys.stderr, flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--laws", type=int, required=True)
    parser.add_argument("--articles", type=int, default=10, help="articles per law")
    parser.add_argument("--cites", type=float, default=2.0, help="references per article")
    parser.add_argument("--limit-mb", type=int, default=8192)
    parser.add_argument("--server-limit-mb", type=int, help="--memory-limit, if not --limit-mb")
    args = parser.parse_args()
    graph = Graph(args.laws, args.articles, args.cites)
    report: dict[str, Any] = {"args": vars(args), "image": image()}
    url = start(args.limit_mb, args.server_limit_mb)
    try:
        wait_ready(url)
        os.environ.update(MEMGRAPH_URL=url, MEMGRAPH_USER=USER, MEMGRAPH_PASSWORD=PASSWORD)
        settings = Settings()
        with MemgraphStore(settings) as store:
            store.ensure_schema()
        time.sleep(5)
        measure(report, "idle_empty", url, lambda: None)
        measure(report, "load", url, lambda: {"written": load(url, graph)})
        time.sleep(40)  # one storage GC cycle
        measure(report, "idle_loaded", url, lambda: time.sleep(5))
        measure(report, "queries_1", url, lambda: queries(settings, graph, 300, 1))
        measure(report, "queries_8", url, lambda: queries(settings, graph, 800, 8))
        measure(report, "rewrite", url, lambda: rewrite(url, graph))

        def snapshot() -> None:
            with (
                GraphDatabase.driver(url, auth=(USER, PASSWORD)) as driver,
                driver.session() as session,
            ):
                session.run("CREATE SNAPSHOT").consume()

        measure(report, "snapshot", url, snapshot)

        def restart() -> dict[str, float]:
            docker("restart", "--time", "300", NAME)
            return {"ready_s": round(wait_ready(url), 1)}

        measure(report, "restart", url, restart)
    finally:
        state = docker("inspect", "-f", "{{.State.OOMKilled}} {{.State.Status}}", NAME)
        report["container_at_end"] = state.strip()
        print(json.dumps(report, indent=1))
        docker("rm", "-f", "-v", NAME)
        docker("volume", "rm", NAME)


if __name__ == "__main__":
    main()

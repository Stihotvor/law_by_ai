"""Integration tests of the graph sync: real PostgreSQL, real Memgraph, real tasks.

Memgraph is shared by all xdist workers, so each test uses its own law keys and looks at
the data of these keys only.
"""

from __future__ import annotations

import secrets
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from factories.db_probe import can_connect
from factories.scratch_db import scratch_database
from neo4j import GraphDatabase
from sqlalchemy import create_engine, inspect, text

from config.settings import Settings, get_settings
from core.content_hash import text_digest
from core.security import ADMIN, RequestPrincipal, principal_context
from plugins.relational_db.postgres import PostgreSQLStore
from storage.memgraph import GraphStoreError, MemgraphStore
from tasks import graph as graph_tasks
from tasks.celery_app import REBUILD_GRAPH, SYNC_GRAPH, app

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("eager_celery")]

Graph = tuple[set[tuple[Any, ...]], set[tuple[Any, ...]]]
Snapshot = Callable[[], Graph]
ROOT = Path(__file__).resolve().parents[2]
START = datetime(2024, 1, 1, tzinfo=UTC)


@pytest.fixture
def year() -> str:
    """A year that no other test uses: ``DU/<year>/`` starts all law keys of the test."""
    return str(3000 + secrets.randbelow(7000))


@pytest.fixture
def snapshot(year: str) -> Snapshot:
    """All nodes and edges of the laws of this test, with every property."""
    cfg = Settings()

    def read() -> Graph:
        auth = (cfg.memgraph_user, cfg.memgraph_password)
        with GraphDatabase.driver(cfg.memgraph_url, auth=auth) as raw, raw.session() as session:
            nodes = session.run(
                "MATCH (n:Legal) WHERE n.key STARTS WITH $p "
                "RETURN n.tenant, n.key, n.kind, n.document_id",
                p=f"DU/{year}/",
            ).values()
            edges = session.run(
                "MATCH (s:Legal)-[r]->(t:Legal) WHERE s.key STARTS WITH $p RETURN "
                "s.tenant, s.key, type(r), t.tenant, t.key, r.tenant, r.document_id",
                p=f"DU/{year}/",
            ).values()
        # A duplicate edge would vanish in a set.
        assert len({tuple(e) for e in edges}) == len(edges)
        return {tuple(n) for n in nodes}, {tuple(e) for e in edges}

    return read


@pytest.fixture
def store(postgres_url: str) -> Iterator[PostgreSQLStore]:
    pg = PostgreSQLStore()
    pg.initialize()
    yield pg
    pg.close()


class Corpus:
    """Laws of one test. ``<year>`` in a text is the year of the test."""

    def __init__(self, store: PostgreSQLStore, year: str) -> None:
        self.store = store
        self.year = year
        self.saved: list[tuple[str, str | None]] = []

    def key(self, number: int) -> str:
        return f"DU/{self.year}/{number}"

    def add(self, number: int, content: str, *, tenant: str | None = None, age: int = 0) -> str:
        body = content.replace("<year>", self.year)
        document_id = self.store.save_document(
            {
                "title": "Ustawa",
                "content": body,
                "source": "sejm_eli",
                "source_url": f"https://example.invalid/{self.year}/{secrets.token_hex(8)}",
                "metadata": {"eli": self.key(number)},
                "last_updated": START - timedelta(days=age),
            },
            tenant,
        )
        self.saved.append((document_id, tenant))
        with principal_context(RequestPrincipal("admin@example.com", ADMIN)):
            self.store.approve(document_id, expected_hash=text_digest(body))
        return document_id


@pytest.fixture
def corpus(store: PostgreSQLStore, year: str) -> Iterator[Corpus]:
    found = Corpus(store, year)
    yield found
    for document_id, tenant in found.saved:
        store.delete_document(document_id, tenant)
    drain()


def drain() -> dict[str, int]:
    """Run the task until the queue of this database is empty."""
    total = {"synced": 0, "failed": 0}
    while any((counts := app.tasks[SYNC_GRAPH].delay().get()).values()):
        total = {name: total[name] + counts[name] for name in total}
        if counts["failed"]:
            break
    return total


def _queue(document_id: str) -> list[tuple[Any, ...]]:
    engine = create_engine(get_settings().postgres_url)
    try:
        with engine.connect() as conn:
            rows = conn.execute(
                text("SELECT attempts, last_error FROM graph_sync WHERE document_id = :d"),
                {"d": document_id},
            )
            return [tuple(row) for row in rows]
    finally:
        engine.dispose()


CITING = "Art. 1. Stosuje się art. 7 ustawy z dnia 5 maja <year> r. o x (Dz. U. poz. 2)."
CITED = "Art. 7. Treść.\nArt. 8. W sprawach z art. 7 decyduje organ."


def test_links_appear_in_any_order(corpus: Corpus, snapshot: Snapshot) -> None:
    a = corpus.add(1, CITING)
    drain()
    law, article = corpus.key(1), f"{corpus.key(1)}#art-1"
    shared = "*shared*"
    assert snapshot() == (
        {(shared, law, "law", a), (shared, article, "article", a)},
        {(shared, article, "PART_OF", shared, law, shared, a)},
    )
    b = corpus.add(2, CITED)
    drain()
    target = corpus.key(2)
    _, edges = snapshot()
    assert (shared, law, "CITES", shared, target, shared, a) in edges
    assert (shared, article, "CITES", shared, f"{target}#art-7", shared, a) in edges
    assert (shared, f"{target}#art-8", "CITES", shared, f"{target}#art-7", shared, b) in edges
    assert len(edges) == 1 + 2 + 2 + 1


@pytest.mark.parametrize("how", ["reject", "delete"])
def test_a_rejected_or_deleted_document_leaves_nothing(
    corpus: Corpus, snapshot: Snapshot, how: str
) -> None:
    corpus.add(1, CITING)
    b = corpus.add(2, CITED)
    drain()
    if how == "reject":
        with principal_context(RequestPrincipal("admin@example.com", ADMIN)):
            corpus.store.reject(b)
    else:
        corpus.store.delete_document(b)
    drain()
    nodes, edges = snapshot()
    assert not [n for n in nodes if b in n]
    assert not [e for e in edges if b in e]
    assert {n[1] for n in nodes} == {corpus.key(1), f"{corpus.key(1)}#art-1"}
    assert len(edges) == 1
    # The citing law still knows its link: the target comes back with its document.
    corpus.add(2, CITED)
    drain()
    assert len(snapshot()[1]) == 6


def test_memgraph_down_is_visible_and_the_removal_runs_again(
    corpus: Corpus, snapshot: Snapshot, monkeypatch: pytest.MonkeyPatch
) -> None:
    document_id = corpus.add(2, CITED)
    drain()
    before = snapshot()
    corpus.store.delete_document(document_id)
    with monkeypatch.context() as patch:
        patch.setenv("MEMGRAPH_URL", "bolt://127.0.0.1:1")
        for attempts in (1, 2):
            with pytest.raises(GraphStoreError):
                app.tasks[SYNC_GRAPH].delay().get()
            assert _queue(document_id) == [(attempts, "GraphStoreError")]
    assert snapshot() == before
    drain()
    assert snapshot() == (set(), set())
    assert _queue(document_id) == []


def test_rebuild_gives_the_same_graph_twice(
    corpus: Corpus, snapshot: Snapshot, year: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    corpus.add(1, CITING)
    corpus.add(2, CITED)
    corpus.add(2, CITED, tenant="A")
    corpus.add(3, CITING, tenant="A")
    corpus.add(4, CITING, tenant="B")
    corpus.add(2, "Art. 9. Stara treść.", age=5)
    drain()
    before = snapshot()

    all_ids = MemgraphStore.document_ids
    with MemgraphStore(Settings()) as graph:
        graph.upsert_node(f"DU/{year}/9", "law", document_id=f"gone-{year}", tenant_id="A")
        assert f"gone-{year}" in graph.document_ids()
        for document_id, _ in corpus.saved:
            graph.remove_document(document_id)
    assert {n[3] for n in snapshot()[0]} == {f"gone-{year}"}

    # Other workers share this Memgraph: only the orphan of this test may be removed.
    mine = {document_id for document_id, _ in corpus.saved} | {f"gone-{year}"}
    monkeypatch.setattr(MemgraphStore, "document_ids", lambda self: all_ids(self) & mine)
    for _ in range(2):
        assert app.tasks[REBUILD_GRAPH].delay().get() >= 5
        drain()
        assert snapshot() == before


def test_the_newest_copy_stands_for_the_law(corpus: Corpus, snapshot: Snapshot) -> None:
    corpus.add(1, CITING)
    new = corpus.add(2, CITED)
    drain()
    before = snapshot()
    old = corpus.add(2, "Art. 9. Stara treść.", age=5)
    drain()
    assert snapshot() == before
    corpus.store.delete_document(new)
    drain()
    nodes, edges = snapshot()
    assert {n[1] for n in nodes if n[3] == old} == {corpus.key(2), f"{corpus.key(2)}#art-9"}
    assert not [e for e in edges if new in e]


def test_an_edit_replaces_the_law(corpus: Corpus, snapshot: Snapshot) -> None:
    document_id = corpus.add(2, CITED)
    drain()
    corpus.store.update_document(document_id, {"content": "Art. 1. Nowa treść."})
    drain()
    assert snapshot()[0] == set()  # a changed text waits for a new approval
    with principal_context(RequestPrincipal("admin@example.com", ADMIN)):
        corpus.store.approve(document_id, expected_hash=text_digest("Art. 1. Nowa treść."))
    drain()
    assert {n[1] for n in snapshot()[0]} == {corpus.key(2), f"{corpus.key(2)}#art-1"}
    corpus.store.update_document(document_id, {"metadata": {"eli": corpus.key(5)}})
    drain()
    assert {n[1] for n in snapshot()[0]} == {corpus.key(5), f"{corpus.key(5)}#art-1"}


@pytest.mark.security
def test_tenant_copy_takes_over_and_gives_back_its_own_links(
    corpus: Corpus, snapshot: Snapshot
) -> None:
    corpus.add(2, CITED)
    a = corpus.add(1, CITING, tenant="A")
    b = corpus.add(1, CITING, tenant="B")
    drain()
    before = snapshot()

    def targets(document_id: str) -> set[str]:
        return {e[3] for e in snapshot()[1] if e[6] == document_id and e[2] == "CITES"}

    assert (targets(a), targets(b)) == ({"*shared*"}, {"*shared*"})
    copy = corpus.add(2, CITED, tenant="A")
    drain()
    assert (targets(a), targets(b)) == ({"A"}, {"*shared*"})
    # No edge joins two tenants.
    assert all({e[0], e[3]} - {"*shared*"} <= {e[5]} for e in snapshot()[1])
    corpus.store.delete_document(copy, "A")
    drain()
    assert snapshot() == before


def test_the_job_syncs_all_tenants_as_the_app_role_and_reads_keep_them_apart(
    corpus: Corpus,
) -> None:
    engine = graph_tasks._make_engine()
    try:
        with engine.connect() as conn:
            assert conn.execute(text("SELECT current_user")).scalar_one() == "lawbyai_app"
    finally:
        engine.dispose()
    shared = corpus.add(2, CITED)
    ids = {"A": corpus.add(1, CITING, tenant="A"), "B": corpus.add(3, CITING, tenant="B")}
    assert drain() == {"synced": 3, "failed": 0}

    with MemgraphStore() as graph:

        def sources(tenant: str | None) -> set[str]:
            """Laws of the corpus from which *tenant* can walk to the shared law."""
            found = set()
            for number in (1, 2, 3):
                keys = {
                    node.key
                    for node in graph.dependencies(corpus.key(number), "CITES", tenant_id=tenant)
                }
                if corpus.key(2) in keys:
                    found.add(corpus.key(number))
            return found

        assert sources(None) == set()
        assert sources("A") == {corpus.key(1)}
        assert sources("B") == {corpus.key(3)}
        # The approve and the reject of a tenant document reach the graph too.
        with principal_context(RequestPrincipal("admin@example.com", ADMIN)):
            corpus.store.reject(ids["A"])
        drain()
        assert sources("A") == set()
        assert sources("B") == {corpus.key(3)}
        assert graph.document_ids() & {shared, *ids.values()} == {shared, ids["B"]}


def test_a_document_that_fails_does_not_block_the_others(
    corpus: Corpus, snapshot: Snapshot, monkeypatch: pytest.MonkeyPatch
) -> None:
    bad = corpus.add(1, CITING)
    corpus.add(2, CITED)
    real = graph_tasks.GraphSync.sync

    def sync(self: Any, document_id: str) -> None:
        if document_id == bad:
            raise RuntimeError("text of the document")
        real(self, document_id)

    with monkeypatch.context() as patch:
        patch.setattr(graph_tasks.GraphSync, "sync", sync)
        assert drain()["failed"] == 1
    assert _queue(bad) == [(1, "RuntimeError")]
    assert {n[1].partition("#")[0] for n in snapshot()[0]} == {corpus.key(2)}
    drain()
    assert _queue(bad) == []


def test_only_one_run_works_at_a_time(corpus: Corpus) -> None:
    document_id = corpus.add(1, CITING)
    engine = create_engine(get_settings().postgres_url)
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT pg_advisory_lock(:k)"), {"k": graph_tasks.GRAPH_LOCK_KEY})
            conn.commit()
            assert app.tasks[SYNC_GRAPH].delay().get() == {"synced": 0, "failed": 0}
            assert _queue(document_id) == [(0, None)]
    finally:
        engine.dispose()


def test_beat_runs_the_sync_each_minute() -> None:
    entry = app.conf.beat_schedule["sync-graph"]
    assert entry["task"] == SYNC_GRAPH
    assert len(entry["schedule"].minute) == 60


def test_migration_queues_existing_laws_and_goes_down() -> None:
    if not can_connect(get_settings().postgres_url):
        pytest.skip("PostgreSQL unavailable")
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    with scratch_database("mig395") as db, pytest.MonkeyPatch.context() as mp:
        mp.setenv("POSTGRES_URL", db.app_url)
        mp.setenv("POSTGRES_OWNER_URL", db.owner_url)
        engine = create_engine(db.owner_url)
        try:
            command.upgrade(cfg, "d2e8b5f0a471-1")
            with engine.begin() as conn:
                for name, status, eli in (
                    ("law", "approved", "DU/2024/1"),
                    ("draft", "needs_review", "DU/2024/1"),
                    ("no-eli", "approved", None),
                ):
                    conn.execute(
                        text(
                            "INSERT INTO legal_document (id, title, content, source, source_url, "
                            "status, metadata, last_updated, is_processed) "
                            "VALUES (:id, 't', 'c', 's', :id, :status, jsonb_strip_nulls("
                            "jsonb_build_object('eli', CAST(:eli AS text))), now(), false)"
                        ),
                        {"id": name, "status": status, "eli": eli},
                    )
            command.upgrade(cfg, "d2e8b5f0a471")
            with engine.begin() as conn:
                queued = "SELECT document_id FROM graph_sync ORDER BY 1"
                assert list(conn.scalars(text(queued))) == ["law"]
                conn.execute(text("DELETE FROM legal_document WHERE id = 'no-eli'"))
                assert list(conn.scalars(text(queued))) == ["law", "no-eli"]
            command.downgrade(cfg, "d2e8b5f0a471-1")
            assert not inspect(engine).has_table("graph_sync")
            with engine.begin() as conn:  # no trigger is left behind
                conn.execute(text("DELETE FROM legal_document"))
            command.upgrade(cfg, "head")
            assert inspect(engine).has_table("graph_sync")
        finally:
            engine.dispose()

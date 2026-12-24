"""SQL guards of the link store and the sync queue, with a fake ``Session``."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy.dialects import postgresql

from core.document_links import DocumentLink, LawDocument
from plugins.relational_db import document_links, graph_sync
from plugins.relational_db.document_links import PostgresDocumentLinkStore
from plugins.relational_db.graph_sync import PostgresGraphSyncQueue, QueueItem

KEY = "DU/2024/2"
NOW = datetime(2026, 1, 2, tzinfo=UTC)
LAW = LawDocument("d", "A", KEY, "u", "t")
LINK = DocumentLink("DU/2024/1", "CITES", KEY, None, "q")


class FakeSession:
    """Answers every statement with ``rows`` and keeps the SQL."""

    def __init__(self) -> None:
        self.rows: list[Any] = []
        self.sql: list[str] = []
        self.batches: list[Any] = []

    def __call__(self, _engine: object) -> FakeSession:
        return self

    def __enter__(self) -> FakeSession:
        return self

    def __exit__(self, *_: object) -> None:
        return None

    def begin(self) -> FakeSession:
        return self

    def execute(self, stmt: Any, params: Any = None) -> FakeSession:
        compiled = stmt.compile(dialect=postgresql.dialect())
        self.sql.append(f"{' '.join(str(compiled).split())} | {compiled.params}")
        self.batches.append(params)
        return self

    def __iter__(self) -> Any:
        return iter(self.rows)

    def one_or_none(self) -> Any:
        return self.rows[0] if self.rows else None

    def scalar_one(self) -> Any:
        return self.rows[0]

    def scalars(self) -> list[Any]:
        return self.rows


@pytest.fixture
def session(monkeypatch: pytest.MonkeyPatch) -> FakeSession:
    fake = FakeSession()
    monkeypatch.setattr(document_links, "Session", fake)
    monkeypatch.setattr(graph_sync, "Session", fake)
    return fake


@pytest.fixture
def links(session: FakeSession) -> PostgresDocumentLinkStore:
    engine: Any = None
    return PostgresDocumentLinkStore(engine)


@pytest.fixture
def queue(session: FakeSession) -> PostgresGraphSyncQueue:
    engine: Any = None
    return PostgresGraphSyncQueue(engine)


def test_reads_take_approved_laws_only(
    links: PostgresDocumentLinkStore, session: FakeSession
) -> None:
    session.rows = [("b", KEY), ("a", KEY), ("x", "no id")]
    assert links.current_law_ids() == ["a", "b"]
    session.rows = [("A", KEY, "u", "t")]
    assert links.read_law("d") == LAW
    session.rows = [("A", "no id", "u", "t")]
    assert links.read_law("d") is None
    session.rows = [("d", "u", "t")]
    assert links.current_law("A", KEY) == LAW
    session.rows = []
    assert links.current_law("A", KEY) is None
    assert all("'approved'" in sql for sql in session.sql)


def test_links_of_a_tenant_reach_only_its_own_or_shared_laws(
    links: PostgresDocumentLinkStore, session: FakeSession
) -> None:
    row = SimpleNamespace(
        document_id="s",
        source_key=LINK.source_key,
        relationship=LINK.relationship,
        target_key=KEY,
        reason=None,
        quote="q",
    )
    session.rows = [("A", row)]
    assert links.links_into("A", KEY) == [("A", "s", LINK)]
    assert "legal_document.tenant_id = " in session.sql[0]
    links.links_into(None, KEY)
    assert "legal_document.tenant_id = " not in session.sql[1]
    session.rows = [row]
    assert links.links_of("s") == [LINK]


def test_replace_locks_the_document_and_writes_in_parts(
    links: PostgresDocumentLinkStore, session: FakeSession
) -> None:
    session.rows = [("d",)]
    assert links.replace_links("d", [LINK] * 1001)
    assert "FOR UPDATE" in session.sql[0]
    assert session.sql[1].startswith("DELETE FROM document_link")
    assert [len(batch) for batch in session.batches[2:]] == [1000, 1]
    assert session.batches[2][0]["target_law"] == KEY
    session.rows, session.sql = [], []
    assert not links.replace_links("d", [LINK])
    assert len(session.sql) == 1


def test_clear_other_links_keeps_the_current_copy(
    links: PostgresDocumentLinkStore, session: FakeSession
) -> None:
    links.clear_other_links(LAW)
    assert session.sql[0].startswith("DELETE FROM document_link")
    assert "legal_document.id != " in session.sql[0]
    assert "legal_document.tenant_id IS NOT DISTINCT FROM" in session.sql[0]


def test_queue_removes_only_the_version_it_read(
    queue: PostgresGraphSyncQueue, session: FakeSession
) -> None:
    session.rows = [("d", 3)]
    item = queue.next(NOW)
    assert item is not None
    assert item == QueueItem("d", 3)
    queue.done(item)
    queue.failed(item, "E" * 200)
    for sql in session.sql[1:]:
        assert "graph_sync.document_id = " in sql
        assert "graph_sync.version = " in sql
    assert "E" * 128 in session.sql[2]
    assert "E" * 129 not in session.sql[2]
    session.rows = []
    assert queue.next(NOW) is None


def test_queue_add_and_counts(queue: PostgresGraphSyncQueue, session: FakeSession) -> None:
    queue.add([])
    assert session.sql == []
    queue.add([str(n) for n in range(10_001)])
    assert len(session.sql) == 2
    assert "ON CONFLICT (document_id) DO UPDATE" in session.sql[1]
    session.rows = [4]
    assert queue.pending() == 4
    session.rows = [NOW]
    assert queue.now() == NOW

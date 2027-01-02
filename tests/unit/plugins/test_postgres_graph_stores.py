"""SQL guards of the link store and the sync queue, with a fake ``Session``."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy.dialects import postgresql

from core.document_links import (
    ActTitle,
    DocumentLink,
    IncomingLink,
    LawDocument,
    LinkQueue,
    RelatedLaw,
    RelatedLaws,
)
from core.security import get_current_tenant, tenant_context
from plugins.relational_db import document_links, graph_sync
from plugins.relational_db.document_links import (
    PostgresDocumentLinkStore,
    PostgresLawLinkReader,
)
from plugins.relational_db.graph_sync import PostgresGraphSyncQueue, QueueItem
from plugins.relational_db.postgres import PostgreSQLStore

KEY = "DU/2024/2"
NOW = datetime(2026, 1, 2, tzinfo=UTC)
LAW = LawDocument("d", "A", KEY, "u", "t")
LINK = DocumentLink("DU/2024/1", "CITES", KEY, None, "q")


class FakeSession:
    """Answers every statement with ``rows`` and keeps the SQL."""

    def __init__(self) -> None:
        self.rows: list[Any] = []
        self.replies: list[list[Any]] = []  # used before ``rows``, one for each statement
        self.tenants: list[str | None] = []
        self.sql: list[str] = []
        self.batches: list[Any] = []
        self.found: list[Any] = []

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
        self.tenants.append(get_current_tenant())
        self.found = self.replies.pop(0) if self.replies else self.rows
        return self

    def __iter__(self) -> Any:
        return iter(self.found)

    def one_or_none(self) -> Any:
        return self.found[0] if self.found else None

    def scalar_one(self) -> Any:
        return self.found[0]

    def scalars(self) -> FakeSession:
        return self

    def all(self) -> list[Any]:
        return self.found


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


def test_reads_run_as_the_tenant_of_the_document(
    links: PostgresDocumentLinkStore, session: FakeSession
) -> None:
    session.rows = [("b", KEY), ("a", KEY), ("x", "no id")]
    assert links.current_law_ids() == ["a", "b"]
    session.replies = [[("A",)], [(KEY, "u", "t")]]
    assert links.read_law("d") == LAW
    assert session.tenants[-2:] == [None, "A"]
    assert "'approved'" in session.sql[-1]
    session.replies = [[("A",)], [("no id", "u", "t")]]
    assert links.read_law("d") is None
    session.replies = [[("A",)], []]  # deleted between the two reads
    assert links.read_law("d") is None
    session.replies = [["d", "old"], [(KEY, "u", "t")]]
    assert links.current_law("A", KEY) == LAW
    assert session.tenants[-1] == "A"
    session.rows = []
    assert links.read_law("d") is None
    assert links.current_law("A", KEY) is None


def test_link_lists(links: PostgresDocumentLinkStore, session: FakeSession) -> None:
    session.rows = [("A", "s", "DU/2024/1", "CITES", KEY)]
    assert links.links_into("A", KEY) == [IncomingLink("A", "s", "DU/2024/1", "CITES", KEY)]
    session.rows = [
        SimpleNamespace(
            source_key=LINK.source_key,
            relationship=LINK.relationship,
            target_key=KEY,
            reason=None,
            quote="q",
        )
    ]
    assert links.links_of("s") == [LINK]


def test_replace_locks_the_document_and_writes_in_parts(
    links: PostgresDocumentLinkStore, session: FakeSession
) -> None:
    session.rows = [("d",)]
    assert links.replace_links(LAW, [LINK] * 1001)
    assert set(session.tenants) == {"A"}
    assert "FOR UPDATE" in session.sql[0]
    assert session.sql[1].startswith("DELETE FROM document_link")
    assert [len(batch) for batch in session.batches[2:]] == [1000, 1]
    assert session.batches[2][0]["target_law"] == KEY
    session.rows, session.sql = [], []
    assert not links.replace_links(LAW, [LINK])
    assert len(session.sql) == 1


def test_clear_other_links_keeps_the_current_copy(
    links: PostgresDocumentLinkStore, session: FakeSession
) -> None:
    session.rows = ["d", "old"]
    links.clear_other_links(LAW)
    assert session.sql[1].startswith("DELETE FROM document_link")
    assert "['old']" in session.sql[1]
    assert set(session.tenants) == {"A"}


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


def test_related_laws_are_read_as_the_tenant_of_the_context(session: FakeSession) -> None:
    other, own, absent = "DU/2024/3", "DU/2024/4", "DU/2024/5"
    session.replies = [
        [(KEY, "A")],  # the opened document
        [(other, "CITES"), (other, "AMENDS"), (absent, "CITES")],
        [(other, "d-other", "Other")],  # copies of the targets
        [(absent, "Dated")],  # titles of the article wordings
        [ActTitle(absent, "From the Sejm", True, False)],
        [(own, "old", "REPEALS"), (own, "new", "CITES")],  # incoming links
        [(own, "new", "Own"), (own, "old", "Own, old")],  # the first copy wins
        [("boom",)],  # queued for the opened law: the last try failed
        [(None,)],  # queued for any law: not tried yet
    ]
    engine: Any = None
    with tenant_context("A"):
        found = PostgresLawLinkReader(engine).related("d")
    assert found == RelatedLaws(
        (
            RelatedLaw(other, ("AMENDS", "CITES"), "d-other", "Other"),
            RelatedLaw(absent, ("CITES",), None, "Dated", text_html=True, dated=True),
        ),
        (RelatedLaw(own, ("CITES",), "new", "Own"),),
        LinkQueue.FAILED,
        LinkQueue.WAITING,
    )
    assert session.tenants == ["A"] * 9
    for sql in session.sql:
        # Titles of the wordings and of the Sejm are public; the rest is of a tenant.
        if "FROM law_version" not in sql and "FROM act_title" not in sql:
            assert "legal_document.tenant_id" in sql


def test_a_law_outside_documents_takes_the_sejm_title_or_none(session: FakeSession) -> None:
    named, unknown = "DU/2024/3", "DU/2024/4"
    session.replies = [
        [(KEY, None)],
        [(unknown, "CITES"), (named, "CITES")],
        [],  # no copies
        [],  # no article wordings
        [ActTitle(named, "From the Sejm", True, True)],
    ]
    engine: Any = None
    found = PostgresLawLinkReader(engine).related("d")
    assert found is not None
    assert found.outgoing == (
        RelatedLaw(named, ("CITES",), None, "From the Sejm", text_html=True, text_pdf=True),
        RelatedLaw(unknown, ("CITES",), None, None),
    )
    assert (found.outgoing_queue, found.incoming_queue) == (None, None)


@pytest.mark.parametrize("opened", [[], [(None, None)]])
def test_a_document_that_is_not_a_readable_law_has_no_related_laws(
    session: FakeSession, opened: list[Any]
) -> None:
    session.rows = opened
    engine: Any = None
    assert PostgresLawLinkReader(engine).related("d") is None
    assert len(session.sql) == 1


def test_a_law_without_links_reads_no_copies(session: FakeSession) -> None:
    session.replies = [[(KEY, None)], [], [], [], []]
    engine: Any = None
    assert PostgresLawLinkReader(engine).related("d") == RelatedLaws((), ())
    assert len(session.sql) == 5  # the law, both lists and both queue states


def test_the_store_makes_a_related_laws_reader_on_its_engine(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = PostgreSQLStore()
    monkeypatch.setattr(store, "_ensure_initialized", lambda: None)
    with pytest.raises(RuntimeError, match="engine is not initialized"):
        store.law_link_reader()
    monkeypatch.setattr(store, "_engine", object())
    assert isinstance(store.law_link_reader(), PostgresLawLinkReader)

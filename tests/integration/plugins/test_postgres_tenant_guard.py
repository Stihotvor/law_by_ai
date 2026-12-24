"""Integration tests: tenant guard on the document calls of the store.

Write guard QA cases from ``docs/design/tenant-write-guard/qa.md``; read and
delete guard cases from ``docs/design/tenant-read-guard/tasks.md``. Rows:
``A1`` (tenant ``A``), ``B1`` (tenant ``B``), ``S1`` (shared, NULL). Needs a
live PostgreSQL; skipped when it is unreachable.
"""

from __future__ import annotations

import copy
import logging
import threading
import time
import uuid
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

import pytest
from factories.db_probe import can_connect
from sqlalchemy import create_engine, event, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from config.settings import get_settings
from core.security import tenant_context
from plugins.relational_db import postgres
from plugins.relational_db.postgres import PostgreSQLStore, StoreDocumentNotFoundError

pytestmark = pytest.mark.integration

_LOGGER = "plugins.relational_db.postgres"
_TENANTS = {"A1": "A", "B1": "B", "S1": None}
# Seconds a test waits for another thread or for a lock waiter.
_WAIT_SECONDS = 10.0
_DB_TIMEOUT = "5s"  # shorter than _WAIT_SECONDS, so the join limit is never reached
# Distinctive payload tenant: it must never show up in a warning.
_PAYLOAD_TENANT = "tenant-secret-b7"
# Keys in a ``get_document`` dict (``mappers.doc_to_dict``).
_DOCUMENT_FIELD_COUNT = 10


def _owner_exec(sql: str) -> None:
    engine = create_engine(get_settings().postgres_owner_url, future=True)
    try:
        with engine.begin() as conn:
            conn.execute(text(sql))
    finally:
        engine.dispose()


def _payload(**extra: Any) -> dict[str, Any]:
    return {
        "title": "Original",
        "content": "Body",
        "source": "test",
        "source_url": "https://example.invalid/",
        "metadata": {"pages": 1},
        "is_processed": False,
        **extra,
    }


@pytest.fixture
def store() -> Iterator[PostgreSQLStore]:
    """Fresh store as the app role; the owner empties ``legal_document``."""
    if not can_connect(get_settings().postgres_url):
        pytest.skip("PostgreSQL unavailable")
    _owner_exec("TRUNCATE legal_document CASCADE")
    s = PostgreSQLStore()
    s.initialize()
    yield s
    s.close()


@pytest.fixture
def rows(store: PostgreSQLStore) -> dict[str, str]:
    """Insert ``A1``, ``B1`` and ``S1``; return name -> id."""
    ids: dict[str, str] = {}
    for name, tenant in _TENANTS.items():
        with tenant_context(None):
            ids[name] = store.save_document(_payload(id=str(uuid.uuid4())), tenant_id=tenant)
    return ids


def _snapshot(store: PostgreSQLStore, doc_id: str, tenant: str | None) -> dict[str, Any]:
    with tenant_context(None):
        fetched = store.get_document(doc_id, tenant_id=tenant)
    assert fetched is not None
    assert len(fetched) == _DOCUMENT_FIELD_COUNT
    return fetched


def _ids(docs: list[dict[str, Any]]) -> set[str]:
    return {d["id"] for d in docs}


def _warnings(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [
        r.getMessage() for r in caplog.records if r.name == _LOGGER and r.levelno == logging.WARNING
    ]


def _assert_not_found(exc: BaseException, doc_id: str) -> None:
    assert isinstance(exc, StoreDocumentNotFoundError)
    assert str(exc) == f"Document not found: {doc_id}"


def test_insert_takes_context_tenant_not_payload_tenant(
    store: PostgreSQLStore, caplog: pytest.LogCaptureFixture
) -> None:
    """QA-1: an insert takes the context tenant; payload ``tenant_id`` is dropped, warned."""
    caplog.set_level(logging.WARNING, logger=_LOGGER)
    with tenant_context("A"):
        doc_id = store.save_document(_payload(tenant_id=_PAYLOAD_TENANT))
    assert _snapshot(store, doc_id, "A")["tenant_id"] == "A"
    warnings = _warnings(caplog)
    assert len(warnings) == 1
    assert "tenant_id" in warnings[0]
    assert _PAYLOAD_TENANT not in warnings[0]
    assert doc_id not in warnings[0]


def test_insert_without_tenant_is_shared(store: PostgreSQLStore) -> None:
    """QA-2: an insert with no tenant stores a shared (NULL) row."""
    with tenant_context(None):
        doc_id = store.save_document(_payload(tenant_id="B"))
    assert _snapshot(store, doc_id, None)["tenant_id"] is None


def test_upsert_of_foreign_id_raises_and_inserts_nothing(
    store: PostgreSQLStore, rows: dict[str, str]
) -> None:
    """QA-3: an upsert of a foreign id raises not found and writes nothing."""
    before = _snapshot(store, rows["B1"], "B")
    with tenant_context("A"), pytest.raises(StoreDocumentNotFoundError) as info:
        store.save_document(_payload(id=rows["B1"], title="x"))
    _assert_not_found(info.value, rows["B1"])
    assert _snapshot(store, rows["B1"], "B") == before
    assert _ids(store.get_recent_changes(tenant_id="A")) == {rows["A1"], rows["S1"]}


def test_update_of_foreign_row_raises(store: PostgreSQLStore, rows: dict[str, str]) -> None:
    """QA-4: an update of a foreign row raises not found and keeps the row."""
    before = _snapshot(store, rows["B1"], "B")
    with tenant_context("A"), pytest.raises(StoreDocumentNotFoundError):
        store.update_document(rows["B1"], {"title": "x"})
    assert _snapshot(store, rows["B1"], "B") == before


def test_foreign_and_missing_ids_give_same_error(
    store: PostgreSQLStore, rows: dict[str, str]
) -> None:
    """QA-5: foreign and missing ids raise the same error type and text."""
    missing = str(uuid.uuid4())
    errors: list[BaseException] = []
    with tenant_context("A"):
        for doc_id in (rows["B1"], missing):
            with pytest.raises(StoreDocumentNotFoundError) as info:
                store.update_document(doc_id, {"title": "x"})
            errors.append(info.value)
    assert type(errors[0]) is type(errors[1])
    _assert_not_found(errors[0], rows["B1"])
    _assert_not_found(errors[1], missing)
    assert store.get_document(missing) is None


def test_tenant_cannot_write_shared_row(store: PostgreSQLStore, rows: dict[str, str]) -> None:
    """QA-6: a tenant can not update or upsert a shared row."""
    before = _snapshot(store, rows["S1"], None)
    with tenant_context("A"):
        with pytest.raises(StoreDocumentNotFoundError):
            store.update_document(rows["S1"], {"title": "x"})
        with pytest.raises(StoreDocumentNotFoundError):
            store.save_document(_payload(id=rows["S1"], title="x"))
    assert _snapshot(store, rows["S1"], None) == before


def test_no_tenant_cannot_write_tenant_row(store: PostgreSQLStore, rows: dict[str, str]) -> None:
    """QA-7: a caller with no tenant can not update a tenant row."""
    before = _snapshot(store, rows["A1"], "A")
    with tenant_context(None), pytest.raises(StoreDocumentNotFoundError):
        store.update_document(rows["A1"], {"title": "x"})
    assert _snapshot(store, rows["A1"], "A") == before


def test_no_tenant_writes_shared_row(store: PostgreSQLStore, rows: dict[str, str]) -> None:
    """QA-8: a caller with no tenant can update a shared row."""
    with tenant_context(None):
        store.update_document(rows["S1"], {"title": "x"})
    after = _snapshot(store, rows["S1"], None)
    assert after["title"] == "x"
    assert after["tenant_id"] is None


def test_tenant_argument_wins_over_context(store: PostgreSQLStore, rows: dict[str, str]) -> None:
    """QA-9: the ``tenant_id`` argument wins over the context tenant."""
    with tenant_context("B"):
        store.update_document(rows["A1"], {"title": "x"}, tenant_id="A")
    assert _snapshot(store, rows["A1"], "A")["title"] == "x"


def test_update_drops_payload_tenant(
    store: PostgreSQLStore, rows: dict[str, str], caplog: pytest.LogCaptureFixture
) -> None:
    """QA-10: an update drops payload ``tenant_id`` and warns without values."""
    caplog.set_level(logging.WARNING, logger=_LOGGER)
    with tenant_context("A"):
        store.update_document(rows["A1"], {"title": "x", "tenant_id": _PAYLOAD_TENANT})
    after = _snapshot(store, rows["A1"], "A")
    assert (after["title"], after["tenant_id"]) == ("x", "A")
    warnings = _warnings(caplog)
    assert len(warnings) == 1
    assert "tenant_id" in warnings[0]
    assert _PAYLOAD_TENANT not in warnings[0]
    assert "'A'" not in warnings[0]
    assert rows["A1"] not in warnings[0]


def test_empty_tenant_argument_falls_back_to_context(
    store: PostgreSQLStore, rows: dict[str, str]
) -> None:
    """QA-11: an empty ``tenant_id`` argument falls back to the context tenant."""
    before = _snapshot(store, rows["S1"], None)
    with tenant_context("A"):
        with pytest.raises(StoreDocumentNotFoundError):
            store.update_document(rows["S1"], {"title": "x"}, tenant_id="")
        store.update_document(rows["A1"], {"title": "y"}, tenant_id="")
    assert _snapshot(store, rows["S1"], None) == before
    assert _snapshot(store, rows["A1"], "A")["title"] == "y"


def test_not_found_is_caught_as_key_error(store: PostgreSQLStore, rows: dict[str, str]) -> None:
    """QA-12: the not-found error is caught by ``except KeyError`` with plain text."""
    caught: KeyError | None = None
    with tenant_context("A"):
        try:
            store.update_document(rows["B1"], {"title": "x"})
        except KeyError as exc:
            caught = exc
    assert caught is not None
    assert str(caught) == f"Document not found: {rows['B1']}"
    assert isinstance(caught, LookupError)


def test_failed_upsert_keeps_row_and_payload(store: PostgreSQLStore, rows: dict[str, str]) -> None:
    """QA-13: a rejected upsert changes neither the row nor the payload."""
    before = _snapshot(store, rows["B1"], "B")
    payload = _payload(id=rows["B1"], title="x", tenant_id="A", status="approved")
    payload_before = copy.deepcopy(payload)
    with tenant_context("A"), pytest.raises(StoreDocumentNotFoundError):
        store.save_document(payload)
    assert _snapshot(store, rows["B1"], "B") == before
    assert payload == payload_before


@dataclass
class _Hold:
    """Per-test state: the first commit sets *flushed*, then waits for *release*.

    *pids* holds the backend pid of each committing session, in commit order.
    """

    flushed: threading.Event = field(default_factory=threading.Event)
    release: threading.Event = field(default_factory=threading.Event)
    pids: list[int] = field(default_factory=list)


@pytest.fixture
def hold(monkeypatch: pytest.MonkeyPatch) -> _Hold:
    """Patch ``postgres.Session``: the first commit flushes, signals, then waits.

    Every commit first records its backend pid. Later commits run as usual.
    ``monkeypatch`` restores ``Session`` at teardown.
    """
    state = _Hold()

    class _HoldingSession(Session):
        def commit(self) -> None:
            # No autoflush: the second worker must record its pid before its
            # INSERT blocks on the first worker's uncommitted row.
            with self.no_autoflush:
                pid = self.execute(text("SELECT pg_backend_pid()")).scalar_one()
            state.pids.append(pid)
            if not state.flushed.is_set():
                self.flush()
                state.flushed.set()
                assert state.release.wait(_WAIT_SECONDS)
            super().commit()

    @event.listens_for(_HoldingSession, "after_begin")
    def _bound_db_calls(_session: Session, _transaction: Any, connection: Any) -> None:
        # PostgreSQL cancels a stalled call, so every worker ends before its join limit.
        connection.exec_driver_sql(f"SET LOCAL lock_timeout = '{_DB_TIMEOUT}'")
        connection.exec_driver_sql(f"SET LOCAL statement_timeout = '{_DB_TIMEOUT}'")

    monkeypatch.setattr(postgres, "Session", _HoldingSession)
    return state


@pytest.fixture
def other_store(store: PostgreSQLStore) -> Iterator[PostgreSQLStore]:
    """A second store (own engine) next to *store*; closed at teardown."""
    other = PostgreSQLStore()
    other.initialize()
    yield other
    other.close()


def _is_blocked_by(conn: Any, waiter: int, holder: int) -> bool:
    sql = text("SELECT CAST(:holder AS integer) = ANY(pg_blocking_pids(:waiter))")
    return bool(conn.execute(sql, {"holder": holder, "waiter": waiter}).scalar())


def _wait_until_second_blocked_by_first(hold: _Hold, timeout: float = _WAIT_SECONDS) -> None:
    """Block until the second worker's backend is blocked by the first worker's backend."""
    engine = create_engine(get_settings().postgres_url, future=True)
    deadline = time.monotonic() + timeout
    try:
        while time.monotonic() < deadline:
            pids = list(hold.pids)
            if len(pids) >= 2:
                with engine.connect() as conn:
                    if _is_blocked_by(conn, waiter=pids[1], holder=pids[0]):
                        return
            time.sleep(0.05)
    finally:
        engine.dispose()
    pytest.fail("second insert never waited on the first")


def _run(results: dict[str, Any], key: str, call: Any) -> None:
    try:
        results[key] = call()
    except Exception as exc:
        results[key] = exc


def _start(results: dict[str, Any], key: str, call: Any) -> threading.Thread:
    # Daemon: a worker that stalls anywhere cannot hang pytest; the liveness assert reports it.
    thread = threading.Thread(target=_run, args=(results, key, call), daemon=True)
    thread.start()
    return thread


def test_concurrent_insert_of_same_new_id_lets_one_win(
    store: PostgreSQLStore, other_store: PostgreSQLStore, hold: _Hold
) -> None:
    """QA-14: two concurrent inserts of one new id: one wins, one gets ``IntegrityError``."""
    doc_id = str(uuid.uuid4())
    results: dict[str, Any] = {}
    workers: list[threading.Thread] = []
    try:
        workers.append(_start(results, "first", lambda: store.save_document(_payload(id=doc_id))))
        assert hold.flushed.wait(_WAIT_SECONDS)
        workers.append(
            _start(
                results,
                "second",
                lambda: other_store.save_document(
                    _payload(id=doc_id, source_url="https://example.invalid/second")
                ),
            )
        )
        _wait_until_second_blocked_by_first(hold)
    finally:
        hold.release.set()
        for worker in workers:
            worker.join(_WAIT_SECONDS)
    assert not any(worker.is_alive() for worker in workers)
    assert results["first"] == doc_id
    assert isinstance(results["second"], IntegrityError)


@dataclass
class _StaleCounter:
    """Per-test count of rollbacks on the stale session."""

    rollbacks: int = 0


def _stale_session(monkeypatch: pytest.MonkeyPatch) -> _StaleCounter:
    """Patch ``postgres.Session``: a flush of a changed row raises ``StaleDataError``.

    The ``monkeypatch`` fixture restores ``Session`` at teardown.
    """
    counter = _StaleCounter()

    class _StaleSession(Session):
        def flush(self, objects: Any = None) -> None:
            if self.dirty:
                raise StaleDataError("row changed under the session")
            super().flush(objects)

        def rollback(self) -> None:
            counter.rollbacks += 1
            super().rollback()

    monkeypatch.setattr(postgres, "Session", _StaleSession)
    return counter


def test_stale_data_on_commit_maps_to_not_found(
    store: PostgreSQLStore, rows: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """QA-15: ``StaleDataError`` on commit rolls back and raises not found."""
    before = _snapshot(store, rows["A1"], "A")
    counter = _stale_session(monkeypatch)
    with tenant_context("A"), pytest.raises(StoreDocumentNotFoundError) as info:
        store.update_document(rows["A1"], {"title": "x"})
    _assert_not_found(info.value, rows["A1"])
    assert isinstance(info.value.__cause__, StaleDataError)
    assert counter.rollbacks >= 1
    assert _snapshot(store, rows["A1"], "A") == before


# --- read and delete guard (docs/design/tenant-read-guard) -------------------


def test_tenant_reads_own_rows_and_no_foreign_rows(
    store: PostgreSQLStore, rows: dict[str, str]
) -> None:
    """A tenant reads its own rows and never a foreign row in all three reads."""
    assert _snapshot(store, rows["A1"], "A")["id"] == rows["A1"]
    assert store.get_document(rows["B1"], tenant_id="A") is None
    for docs in (
        store.search_documents("Original", tenant_id="A"),
        store.get_recent_changes(tenant_id="A"),
    ):
        assert rows["A1"] in _ids(docs)
        assert rows["B1"] not in _ids(docs)


def test_tenant_sees_shared_rows(store: PostgreSQLStore, rows: dict[str, str]) -> None:
    """A tenant reads shared rows in all three reads."""
    with tenant_context("A"):
        assert store.get_document(rows["S1"]) is not None
        assert rows["S1"] in _ids(store.search_documents("Original"))
        assert rows["S1"] in _ids(store.get_recent_changes())


@pytest.mark.parametrize("name", ["B1", "missing"], ids=["foreign", "missing"])
def test_foreign_id_reads_as_missing(
    store: PostgreSQLStore, rows: dict[str, str], name: str
) -> None:
    """``get_document`` of a foreign id returns ``None``, as for a missing id."""
    doc_id = rows.get(name, str(uuid.uuid4()))
    with tenant_context("A"):
        assert store.get_document(doc_id) is None


def test_no_tenant_reads_only_shared_rows(store: PostgreSQLStore, rows: dict[str, str]) -> None:
    """A caller with no tenant reads only shared rows."""
    with tenant_context(None):
        assert store.get_document(rows["A1"]) is None
        assert store.get_document(rows["S1"]) is not None
        assert _ids(store.search_documents("Original")) == {rows["S1"]}
        assert _ids(store.get_recent_changes()) == {rows["S1"]}


def test_search_limit_applies_after_tenant_filter(store: PostgreSQLStore) -> None:
    """With ``limit=1`` a tenant gets its own row, not a newer foreign row."""
    own = store.save_document(_payload(last_updated="2024-01-01T00:00:00+00:00"), tenant_id="A")
    store.save_document(_payload(last_updated="2025-01-01T00:00:00+00:00"), tenant_id="B")
    assert _ids(store.search_documents("Original", limit=1, tenant_id="A")) == {own}


@pytest.mark.parametrize("name", ["S1", "B1"], ids=["shared", "foreign"])
def test_tenant_cannot_delete_shared_or_foreign_row(
    store: PostgreSQLStore, rows: dict[str, str], name: str
) -> None:
    """A tenant delete of a shared or foreign row is a silent no-op."""
    before = _snapshot(store, rows[name], _TENANTS[name])
    with tenant_context("A"):
        assert store.delete_document(rows[name]) is None
    assert _snapshot(store, rows[name], _TENANTS[name]) == before


def test_tenant_deletes_own_row(store: PostgreSQLStore, rows: dict[str, str]) -> None:
    """A tenant deletes its own row."""
    store.delete_document(rows["A1"], tenant_id="A")
    assert store.get_document(rows["A1"], tenant_id="A") is None


def test_no_tenant_deletes_shared_row(store: PostgreSQLStore, rows: dict[str, str]) -> None:
    """A caller with no tenant deletes a shared row."""
    with tenant_context(None):
        store.delete_document(rows["S1"])
        assert store.get_document(rows["S1"]) is None


def test_no_tenant_cannot_delete_tenant_row(store: PostgreSQLStore, rows: dict[str, str]) -> None:
    """A caller with no tenant cannot delete a tenant row."""
    before = _snapshot(store, rows["A1"], "A")
    with tenant_context(None):
        assert store.delete_document(rows["A1"]) is None
    assert _snapshot(store, rows["A1"], "A") == before

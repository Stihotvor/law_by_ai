"""save_document, update_document and reject share one advisory lock per source URL.

Marked ``integration``: needs a live PostgreSQL. A holder transaction takes the lock, and
a monitor polls ``pg_stat_activity`` until the workers wait on it, so no test depends on
timing. Skipped if PostgreSQL is unreachable.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from threading import Thread
from typing import Any

import pytest
from sqlalchemy import Connection, create_engine, text

from core.content_hash import text_digest
from core.security import ADMIN, RequestPrincipal, principal_context
from core.source_url import normalize_source_url
from plugins.relational_db.postgres import (
    URL_LOCK_NAMESPACE,
    PostgreSQLStore,
    StoreDocumentNotFoundError,
    StoreDocumentRejectedError,
    StoreDocumentTextChangedError,
    _url_lock_key,
)

pytestmark = pytest.mark.integration

ADMIN_EMAIL = "admin@example.com"
_WAITING_SQL = (
    "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() "
    "AND pid <> pg_backend_pid() AND wait_event_type = 'Lock' AND wait_event = :event"
)
_AUDIT_SQL = (
    "INSERT INTO rejected_document (document_id, source_url, source_url_norm, admin, rejected_at) "
    "VALUES (:d, :u, :n, 'holder', now())"
)
_WAIT_TIMEOUT_S = 10.0
_POLL_S = 0.05


@pytest.fixture
def store(postgres_url: str) -> Iterator[PostgreSQLStore]:
    s = PostgreSQLStore()
    s.initialize()
    yield s
    s.close()


@pytest.fixture
def owner_conn(owner_url: str, source_url: str) -> Iterator[Connection]:
    # Depends on source_url so this connection closes first: a test that fails while it
    # holds the lock must release it before the source_url cleanup DELETE runs.
    engine = create_engine(owner_url, future=True)
    with engine.connect() as conn:
        yield conn
        conn.rollback()
    engine.dispose()


@pytest.fixture
def source_url(owner_url: str) -> Iterator[str]:
    value = f"https://example.invalid/urllock/{uuid.uuid4().hex}"
    yield value
    engine = create_engine(owner_url, future=True)
    with engine.begin() as conn:
        conn.execute(
            text("DELETE FROM rejected_document WHERE source_url LIKE :u"), {"u": value + "%"}
        )
        conn.execute(
            text("DELETE FROM legal_document WHERE source_url LIKE :u"), {"u": value + "%"}
        )
    engine.dispose()


def _doc(url: str, **extra: Any) -> dict[str, Any]:
    return {"title": "T", "content": "C", "source": "test", "source_url": url, **extra}


def _reject(store: PostgreSQLStore, doc_id: str) -> None:
    with principal_context(RequestPrincipal(ADMIN_EMAIL, ADMIN)):
        store.reject(doc_id)


def _lock(conn: Connection, url: str) -> None:
    key = _url_lock_key(normalize_source_url(url))
    conn.execute(
        text("SELECT pg_advisory_xact_lock(:ns, :key)"), {"ns": URL_LOCK_NAMESPACE, "key": key}
    )


def _wait_waiting(conn: Connection, event: str, count: int) -> None:
    deadline = time.monotonic() + _WAIT_TIMEOUT_S
    while time.monotonic() < deadline:
        if conn.execute(text(_WAITING_SQL), {"event": event}).scalar_one() >= count:
            return
        time.sleep(_POLL_S)
    raise AssertionError(f"no {count} backend(s) waiting on {event}")


@contextmanager
def _worker(fn: Callable[[], object], errors: list[BaseException]) -> Iterator[Thread]:
    def run() -> None:
        try:
            fn()
        except BaseException as exc:
            errors.append(exc)

    thread = Thread(target=run, daemon=True)
    thread.start()
    try:
        yield thread
    finally:
        thread.join(timeout=_WAIT_TIMEOUT_S)
        assert not thread.is_alive()


@pytest.fixture
def monitor(postgres_url: str) -> Iterator[Connection]:
    # The app role: Postgres shows another role's wait state only to a superuser, and the
    # workers under test run as the app role.
    engine = create_engine(postgres_url, future=True, isolation_level="AUTOCOMMIT")
    with engine.connect() as conn:
        yield conn
    engine.dispose()


def _holder_begin(owner_conn: Connection, url: str) -> None:
    """Hold the URL lock in an open transaction on a separate connection."""
    _lock(owner_conn, url)


def _holder_audit_and_commit(owner_conn: Connection, doc_id: str, url: str) -> None:
    owner_conn.execute(text(_AUDIT_SQL), {"d": doc_id, "u": url, "n": normalize_source_url(url)})
    owner_conn.commit()


def _count_documents(owner_conn: Connection, url: str) -> int:
    row = owner_conn.execute(
        text("SELECT count(*) FROM legal_document WHERE source_url = :u"), {"u": url}
    )
    return int(row.scalar_one())


def test_save_of_rejected_url_waits_for_the_lock_then_raises(
    store: PostgreSQLStore, owner_conn: Connection, monitor: Connection, source_url: str
) -> None:
    errors: list[BaseException] = []
    _holder_begin(owner_conn, source_url)
    with _worker(lambda: store.save_document(_doc(source_url)), errors):
        _wait_waiting(monitor, "advisory", 1)
        assert errors == []
        _holder_audit_and_commit(owner_conn, "other-id", source_url)

    assert len(errors) == 1
    assert isinstance(errors[0], StoreDocumentRejectedError)
    assert _count_documents(owner_conn, source_url) == 0


def test_reject_finishes_after_a_save_that_holds_the_lock(
    store: PostgreSQLStore, owner_conn: Connection, monitor: Connection, source_url: str
) -> None:
    doc_id = store.save_document(_doc(source_url))
    errors: list[BaseException] = []
    _holder_begin(owner_conn, source_url)
    with _worker(lambda: _reject(store, doc_id), errors):
        _wait_waiting(monitor, "advisory", 1)
        owner_conn.commit()

    assert errors == []  # no deadlock (SQLSTATE 40P01) and no other error
    assert store.get_document(doc_id) is None


def test_save_of_the_same_row_during_a_reject_ends_without_deadlock(
    store: PostgreSQLStore, owner_conn: Connection, monitor: Connection, source_url: str
) -> None:
    doc_id = store.save_document(_doc(source_url))
    reject_errors: list[BaseException] = []
    save_errors: list[BaseException] = []
    _holder_begin(owner_conn, source_url)
    with _worker(lambda: _reject(store, doc_id), reject_errors):
        _wait_waiting(monitor, "advisory", 1)
        with _worker(lambda: store.save_document(_doc(source_url, id=doc_id)), save_errors):
            _wait_waiting(monitor, "transactionid", 1)
            owner_conn.commit()

    assert reject_errors == []
    assert len(save_errors) == 1
    assert isinstance(save_errors[0], StoreDocumentRejectedError)
    assert store.get_document(doc_id) is None


def test_save_after_reject_raises_and_leaves_the_dict_unchanged(
    store: PostgreSQLStore, source_url: str
) -> None:
    doc_id = store.save_document(_doc(source_url))
    _reject(store, doc_id)
    document = _doc(source_url + "#frag")

    with pytest.raises(StoreDocumentRejectedError) as caught:
        store.save_document(document)

    assert "id" not in document
    assert source_url not in str(caught.value)


def test_update_to_a_rejected_url_raises_and_keeps_the_row(
    store: PostgreSQLStore, source_url: str
) -> None:
    rejected_id = store.save_document(_doc(source_url + "/rejected"))
    _reject(store, rejected_id)
    keep_id = store.save_document(_doc(source_url + "/keep"))

    with pytest.raises(StoreDocumentRejectedError):
        store.update_document(keep_id, {"source_url": source_url + "/rejected", "title": "X"})

    stored = store.get_document(keep_id)
    assert stored is not None
    assert stored["source_url"] == source_url + "/keep"
    assert stored["title"] == "T"
    store.update_document(keep_id, {"title": "Y"})  # no URL change: no check
    other = store.save_document(_doc(source_url + "/other"))
    _reject(store, other)


def test_update_without_source_url_checks_the_stored_url(
    store: PostgreSQLStore, source_url: str
) -> None:
    rejected_id = store.save_document(_doc(source_url))
    # The same URL of a tenant, saved before the reject: a reject is global.
    sibling_id = store.save_document(_doc(source_url), "urllock")
    _reject(store, rejected_id)

    with pytest.raises(StoreDocumentRejectedError):
        store.update_document(sibling_id, {"title": "Z"}, "urllock")

    stored = store.get_document(sibling_id, "urllock")
    assert stored is not None
    assert stored["title"] == "T"


def _approve(store: PostgreSQLStore, doc_id: str, read: str) -> None:
    with principal_context(RequestPrincipal(ADMIN_EMAIL, ADMIN)):
        store.approve(doc_id, expected_hash=text_digest(read))


def _review_state(owner_conn: Connection, doc_id: str) -> tuple[str, str, int]:
    row = owner_conn.execute(
        text(
            "SELECT content, status, (SELECT count(*) FROM document_review_audit a "
            "WHERE a.document_id = d.id) FROM legal_document d WHERE id = :i"
        ),
        {"i": doc_id},
    ).one()
    return row[0], row[1], row[2]


def test_approve_that_waits_for_a_fetch_does_not_approve_the_new_text(
    store: PostgreSQLStore, owner_conn: Connection, monitor: Connection, source_url: str
) -> None:
    doc_id = store.save_document(_doc(source_url))
    new = _doc(source_url, content="new text")
    fetch_errors: list[BaseException] = []
    approve_errors: list[BaseException] = []
    _holder_begin(owner_conn, source_url)
    # The fetch has the row lock and waits for the URL lock; the approval waits for the fetch.
    with _worker(lambda: store.upsert_document_by_source_url(new), fetch_errors):
        _wait_waiting(monitor, "advisory", 1)
        with _worker(lambda: _approve(store, doc_id, read="C"), approve_errors):
            _wait_waiting(monitor, "transactionid", 1)
            owner_conn.commit()

    assert fetch_errors == []
    assert [type(error) for error in approve_errors] == [StoreDocumentTextChangedError]
    assert _review_state(owner_conn, doc_id) == ("new text", "needs_review", 0)


def test_approve_that_waits_for_a_reject_is_not_found(
    store: PostgreSQLStore, owner_conn: Connection, monitor: Connection, source_url: str
) -> None:
    doc_id = store.save_document(_doc(source_url))
    reject_errors: list[BaseException] = []
    approve_errors: list[BaseException] = []
    _holder_begin(owner_conn, source_url)
    with _worker(lambda: _reject(store, doc_id), reject_errors):
        _wait_waiting(monitor, "advisory", 1)
        with _worker(lambda: _approve(store, doc_id, read="C"), approve_errors):
            _wait_waiting(monitor, "transactionid", 1)
            owner_conn.commit()

    assert reject_errors == []
    assert [type(error) for error in approve_errors] == [StoreDocumentNotFoundError]
    actions = owner_conn.execute(
        text("SELECT action FROM document_review_audit WHERE document_id = :i"), {"i": doc_id}
    )
    assert actions.scalars().all() == ["reject"]


def test_fetch_that_waits_for_an_approve_puts_the_new_text_back_to_review(
    store: PostgreSQLStore, postgres_url: str, monitor: Connection, source_url: str
) -> None:
    doc_id = store.save_document(_doc(source_url))
    new = _doc(source_url, content="new text")
    errors: list[BaseException] = []
    engine = create_engine(postgres_url, future=True)
    with engine.connect() as approver:
        outcome = approver.execute(
            text("SELECT public.approve_document(:i, NULL, :a, :h)"),
            {"i": doc_id, "a": ADMIN_EMAIL, "h": text_digest("C")},
        ).scalar_one()
        assert outcome == "approved"
        with _worker(lambda: store.upsert_document_by_source_url(new), errors):
            _wait_waiting(monitor, "transactionid", 1)
            approver.commit()
        assert errors == []
        assert _review_state(approver, doc_id) == ("new text", "needs_review", 1)
    engine.dispose()

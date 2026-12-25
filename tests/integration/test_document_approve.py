"""Approve a document: ``needs_review`` -> ``approved`` (global review state).

Marked ``integration``: needs a live PostgreSQL. Skipped if it is unreachable.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import datetime

import pytest
from factories.db_probe import can_connect
from sqlalchemy import create_engine, text

from config.settings import get_settings
from core.security import (
    ADMIN,
    USER,
    PrincipalRequiredError,
    RequestPrincipal,
    principal_context,
)
from plugins.relational_db.postgres import PostgreSQLStore, StoreDocumentNotFoundError

pytestmark = pytest.mark.integration

ADMIN_EMAIL = "admin@example.com"


def _approve_as_admin(store: PostgreSQLStore, document_id: str) -> None:
    with principal_context(RequestPrincipal(ADMIN_EMAIL, ADMIN)):
        store.approve(document_id)


def _reject_as_admin(store: PostgreSQLStore, document_id: str) -> None:
    with principal_context(RequestPrincipal(ADMIN_EMAIL, ADMIN)):
        store.reject(document_id)


def _read_row(document_id: str) -> tuple[str, datetime] | None:
    """Read status and last_updated as the owner, which row level security does not bind."""
    engine = create_engine(get_settings().postgres_owner_url, future=True)
    with engine.connect() as conn:
        row = conn.execute(
            text("SELECT status, last_updated FROM legal_document WHERE id = :id"),
            {"id": document_id},
        ).first()
    engine.dispose()
    return None if row is None else (row[0], row[1])


def _status(document_id: str) -> str | None:
    row = _read_row(document_id)
    return None if row is None else row[0]


@pytest.fixture
def source_url() -> Iterator[str]:
    """Unique source URL; reject audit rows are removed afterwards."""
    url = get_settings().postgres_url
    if not can_connect(url):
        pytest.skip("PostgreSQL unavailable")
    value = f"https://example.invalid/approve/{uuid.uuid4().hex}"
    yield value
    # The app role cannot delete audit rows; clean up as the owner.
    engine = create_engine(get_settings().postgres_owner_url, future=True)
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM rejected_document WHERE source_url = :u"), {"u": value})
        conn.execute(text("DELETE FROM legal_document WHERE source_url = :u"), {"u": value})
    engine.dispose()


@pytest.fixture
def store(source_url: str) -> Iterator[PostgreSQLStore]:
    s = PostgreSQLStore()
    s.initialize()
    yield s
    s.close()


def _doc(source_url: str) -> dict[str, str]:
    return {
        "title": "Do zatwierdzenia",
        "content": "Treść",
        "source": "test",
        "source_url": source_url,
    }


def _save(store: PostgreSQLStore, source_url: str, tenant_id: str | None = None) -> str:
    if tenant_id is None:
        return store.save_document(_doc(source_url))
    return store.save_document(_doc(source_url), tenant_id=tenant_id)


def test_approve_sets_needs_review_to_approved(store: PostgreSQLStore, source_url: str) -> None:
    doc_id = _save(store, source_url)
    assert _status(doc_id) == "needs_review"

    _approve_as_admin(store, doc_id)

    assert _status(doc_id) == "approved"


def test_second_approve_is_a_noop(store: PostgreSQLStore, source_url: str) -> None:
    doc_id = _save(store, source_url)
    _approve_as_admin(store, doc_id)

    _approve_as_admin(store, doc_id)

    assert _status(doc_id) == "approved"


def test_approve_missing_id_raises_not_found(store: PostgreSQLStore) -> None:
    missing = f"missing-{uuid.uuid4().hex}"

    with pytest.raises(StoreDocumentNotFoundError, match=missing):
        _approve_as_admin(store, missing)


def test_approve_row_of_another_tenant(store: PostgreSQLStore, source_url: str) -> None:
    doc_id = _save(store, source_url, tenant_id=f"tenant-b-{uuid.uuid4().hex}")

    _approve_as_admin(store, doc_id)

    assert _status(doc_id) == "approved"


def test_approve_keeps_last_updated(store: PostgreSQLStore, source_url: str) -> None:
    doc_id = _save(store, source_url)
    before = _read_row(doc_id)

    _approve_as_admin(store, doc_id)

    after = _read_row(doc_id)
    assert before is not None
    assert after is not None
    assert after[1] == before[1]


def test_approve_after_reject_raises_not_found(store: PostgreSQLStore, source_url: str) -> None:
    doc_id = _save(store, source_url)
    _reject_as_admin(store, doc_id)

    with pytest.raises(StoreDocumentNotFoundError, match=doc_id):
        _approve_as_admin(store, doc_id)

    assert _status(doc_id) is None


@pytest.mark.parametrize(
    "principal",
    [None, RequestPrincipal(ADMIN_EMAIL, USER)],
    ids=["none", "role-user"],
)
def test_approve_refused_principal_leaves_needs_review(
    store: PostgreSQLStore, source_url: str, principal: RequestPrincipal | None
) -> None:
    doc_id = _save(store, source_url)

    with (
        principal_context(principal),
        pytest.raises(PrincipalRequiredError, match=r"principal|admin"),
    ):
        store.approve(doc_id)

    assert _status(doc_id) == "needs_review"

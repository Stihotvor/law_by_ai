"""``PostgresChunkStore`` at unit level: statements, batches and refusals (no PostgreSQL)."""

from __future__ import annotations

from datetime import UTC, date, datetime
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest
from sqlalchemy.dialects import postgresql

from core.chunks import DocumentChunk
from core.security import get_current_tenant, tenant_context
from data.models import LegalDocument
from plugins.relational_db import chunks
from plugins.relational_db.chunks import (
    INSERT_BATCH,
    ChunkDocumentMissingError,
    PostgresChunkStore,
)
from plugins.relational_db.postgres import PostgreSQLStore

URL = "https://example.pl/a"


def _chunk(position: int = 0, document_id: str = "d") -> DocumentChunk:
    return DocumentChunk(document_id, position, 0, 6, "dzieci", URL, "family", "PL", "act")


@pytest.fixture
def session(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    fake = MagicMock()
    fake.__enter__.return_value = fake
    monkeypatch.setattr(chunks, "Session", lambda _engine: fake)
    return fake


def _sql(session: MagicMock) -> list[str]:
    calls = session.execute.call_args_list
    return [str(c.args[0].compile(dialect=postgresql.dialect())) for c in calls]


def test_replace_locks_deletes_then_inserts_in_batches(session: MagicMock) -> None:
    PostgresChunkStore(MagicMock()).replace("d", [_chunk(i) for i in range(INSERT_BATCH + 1)])

    lock, delete, *inserts = _sql(session)
    assert lock.endswith("FOR UPDATE")
    assert delete.startswith("DELETE FROM chunk WHERE chunk.document_id =")
    assert len(inserts) == 2
    assert all(sql.startswith("INSERT INTO chunk") for sql in inserts)


def test_replace_with_no_chunks_only_deletes(session: MagicMock) -> None:
    PostgresChunkStore(MagicMock()).replace("d", [])

    assert len(_sql(session)) == 2


def test_replace_stops_when_the_document_is_missing(session: MagicMock) -> None:
    session.execute.return_value.scalar_one_or_none.return_value = None

    with pytest.raises(ChunkDocumentMissingError):
        PostgresChunkStore(MagicMock()).replace("d", [_chunk()])

    assert len(_sql(session)) == 1


def test_replace_refuses_a_foreign_chunk_before_any_query(session: MagicMock) -> None:
    with pytest.raises(ValueError, match="belong"):
        PostgresChunkStore(MagicMock()).replace("d", [_chunk(document_id="other")])

    session.execute.assert_not_called()


def test_list_maps_rows(session: MagicMock) -> None:
    row: Any = SimpleNamespace(
        document_id="d",
        position=2,
        start_offset=5,
        end_offset=11,
        text="dzieci",
        source_url=URL,
        area=None,
        jurisdiction="PL",
        doc_type="act",
        doc_date=date(2024, 1, 2),
    )
    session.execute.return_value.scalars.return_value = [row]

    (found,) = PostgresChunkStore(MagicMock()).list_for_document("d")

    assert found == DocumentChunk("d", 2, 5, 11, "dzieci", URL, None, "PL", "act", date(2024, 1, 2))
    assert "ORDER BY chunk.position" in _sql(session)[0]


def test_accessor_uses_the_store_engine(monkeypatch: pytest.MonkeyPatch) -> None:
    store = PostgreSQLStore()
    monkeypatch.setattr(store, "_ensure_initialized", lambda: None)
    with pytest.raises(RuntimeError, match="engine"):
        store.chunk_store()

    engine: Any = MagicMock()
    store._engine = engine

    assert store.chunk_store()._engine is engine


def test_exclusive_holds_a_positive_bigint_lock_per_document(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    lock = MagicMock()
    monkeypatch.setattr(chunks, "advisory_lock", lock)
    engine = MagicMock()
    store = PostgresChunkStore(engine)
    for document_id in ("a", "a", "b"):
        with store.exclusive(document_id):
            pass
    keys = [call.args[1] for call in lock.call_args_list]
    assert keys[0] == keys[1] != keys[2]
    assert all(0 <= key < 2**63 for key in keys)
    assert lock.call_args.args[2] == chunks.LOCK_WAIT_SECONDS


def test_sync_facets_copies_the_columns_of_the_document(session: MagicMock) -> None:
    PostgresChunkStore(MagicMock()).sync_facets("d")
    (sql,) = _sql(session)
    assert sql.startswith("UPDATE chunk SET area=legal_document.area,")
    assert "FROM legal_document WHERE chunk.document_id =" in sql
    assert "legal_document.id = chunk.document_id" in sql


def test_state_of_a_document(session: MagicMock) -> None:
    row = ("approved", "taxes", None, None)
    session.execute.return_value.one_or_none.return_value = row
    state = PostgresChunkStore(MagicMock()).state("d")
    assert state is not None
    assert state.facets() == {
        "status": "approved",
        "area": "taxes",
        "jurisdiction": None,
        "type": None,
    }


def test_state_and_load_of_a_missing_document(session: MagicMock) -> None:
    session.execute.return_value.one_or_none.return_value = None
    store = PostgresChunkStore(MagicMock())
    assert store.state("d") is None
    assert store.load("d") is None


def test_load_returns_the_text_and_its_hash(session: MagicMock) -> None:
    row = LegalDocument(
        id="d",
        title="t",
        content="c",
        source="s",
        source_url=URL,
        tenant_id="t1",
        is_processed=True,
        last_updated=datetime(2026, 1, 1, tzinfo=UTC),
    )
    session.execute.return_value.one_or_none.return_value = (row, "ab")
    found = PostgresChunkStore(MagicMock()).load("d")
    assert found is not None
    assert (found.tenant_id, found.content_hash, found.is_processed) == ("t1", "ab", True)
    assert found.document["content"] == "c"


@pytest.mark.parametrize(("returned", "expected"), [("d", True), (None, False)])
def test_mark_processed_tells_if_the_text_is_the_same(
    session: MagicMock, returned: str | None, expected: bool
) -> None:
    session.execute.return_value.scalar_one_or_none.return_value = returned
    assert PostgresChunkStore(MagicMock()).mark_processed("d", "ab") is expected
    (sql,) = _sql(session)
    assert "encode(sha256(convert_to(legal_document.content, 'UTF8')), 'hex') =" in sql


def test_document_ids_and_tenants_use_the_lookups_across_tenants(session: MagicMock) -> None:
    store = PostgresChunkStore(MagicMock())
    session.execute.return_value.scalars.return_value = iter(["b", "c"])
    assert store.document_ids(after="a", limit=2) == ["b", "c"]
    session.execute.return_value = [
        SimpleNamespace(document_id="b", tenant="t1"),
        SimpleNamespace(document_id="c", tenant=None),
    ]
    assert store.tenants(["b", "c", "gone"]) == {"b": "t1", "c": None}
    calls = [(str(c.args[0]), c.args[1]) for c in session.execute.call_args_list]
    assert "document_ids_after" in calls[0][0]
    assert calls[0][1] == {"after": "a", "limit": 2}
    assert "document_tenants" in calls[1][0]
    assert calls[1][1] == {"ids": ["b", "c", "gone"]}


def test_exclusive_sets_the_tenant_of_the_document(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(chunks, "advisory_lock", MagicMock())
    store = PostgresChunkStore(MagicMock())
    monkeypatch.setattr(store, "tenants", lambda ids: {"d": "t-doc"})
    with tenant_context("t-caller"):
        with store.exclusive("d"):
            assert get_current_tenant() == "t-doc"
        with store.exclusive("gone"):
            assert get_current_tenant() is None
        assert get_current_tenant() == "t-caller"


def test_missing_keeps_the_order_of_the_ids(session: MagicMock) -> None:
    session.execute.return_value = [SimpleNamespace(document_id="b", tenant="t1")]
    assert PostgresChunkStore(MagicMock()).missing(["c", "b", "a"]) == ["c", "a"]

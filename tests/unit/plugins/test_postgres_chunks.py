"""``PostgresChunkStore`` at unit level: statements, batches and refusals (no PostgreSQL)."""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest
from sqlalchemy.dialects import postgresql

from core.chunks import DocumentChunk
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

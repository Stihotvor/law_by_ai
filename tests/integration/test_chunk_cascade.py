"""Chunk table and store with a real PostgreSQL: cascade, constraints and grants."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import date
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from factories.scratch_db import ScratchDb, scratch_database
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError, ProgrammingError

from agents.document_processor import DocumentProcessorAgent
from config.settings import get_settings
from core.chunks import DocumentChunk
from core.security import ADMIN, RequestPrincipal, principal_context
from plugins.relational_db.chunks import INSERT_BATCH, ChunkDocumentMissingError
from plugins.relational_db.postgres import PostgreSQLStore

pytestmark = pytest.mark.integration

REPO_ROOT = Path(__file__).resolve().parents[2]
REVISION = "d1c7a5e09b34"
PREVIOUS = "e7b39c60d1f4"


@pytest.fixture
def store(postgres_url: str) -> Iterator[PostgreSQLStore]:
    s = PostgreSQLStore()
    s.initialize()
    yield s
    s.close()


@pytest.fixture
def doc_id(store: PostgreSQLStore) -> Iterator[str]:
    """One shared document; removed afterwards, its audit row too."""
    value = f"chunk-{uuid.uuid4().hex}"
    store.save_document(
        {
            "id": value,
            "title": "Ustawa",
            "content": "Rodzic składa wniosek. " * 150,
            "source": "test",
            "source_url": f"https://example.invalid/{value}",
        }
    )
    yield value
    engine = create_engine(get_settings().postgres_owner_url)
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM legal_document WHERE id = :i"), {"i": value})
        conn.execute(text("DELETE FROM rejected_document WHERE document_id = :i"), {"i": value})
    engine.dispose()


def _chunks(doc_id: str, count: int) -> list[DocumentChunk]:
    return [
        DocumentChunk(doc_id, i, i * 10, i * 10 + 6, "dzieci", "https://example.invalid/a")
        for i in range(count)
    ]


def _count(doc_id: str) -> int:
    engine = create_engine(get_settings().postgres_url)
    with engine.connect() as conn:
        found = conn.execute(
            text("SELECT count(*) FROM chunk WHERE document_id = :i"), {"i": doc_id}
        ).scalar_one()
    engine.dispose()
    return int(found)


def test_processor_chunks_round_trip(store: PostgreSQLStore, doc_id: str) -> None:
    document = store.get_document(doc_id)
    assert document is not None
    document |= {"area": "family", "doc_type": "act", "published_at": date(2024, 1, 2)}
    chunks = DocumentProcessorAgent().chunk(document)
    assert len(chunks) > 1

    store.chunk_store().replace(doc_id, chunks)

    assert store.chunk_store().list_for_document(doc_id) == chunks


@pytest.mark.parametrize("how", ["delete", "reject"])
def test_removing_the_document_removes_its_chunks(
    store: PostgreSQLStore, doc_id: str, how: str
) -> None:
    store.chunk_store().replace(doc_id, _chunks(doc_id, 3))
    assert _count(doc_id) == 3

    if how == "delete":
        store.delete_document(doc_id)
    else:
        with principal_context(RequestPrincipal("admin@example.com", ADMIN)):
            store.reject(doc_id)

    assert _count(doc_id) == 0


def test_foreign_key_cascades(postgres_url: str) -> None:
    engine = create_engine(postgres_url)
    (key,) = inspect(engine).get_foreign_keys("chunk")
    engine.dispose()

    assert key["referred_table"] == "legal_document"
    assert key.get("options", {}).get("ondelete") == "CASCADE"


def test_replace_removes_old_chunks(store: PostgreSQLStore, doc_id: str) -> None:
    chunks = store.chunk_store()
    chunks.replace(doc_id, _chunks(doc_id, INSERT_BATCH + 5))
    assert _count(doc_id) == INSERT_BATCH + 5

    chunks.replace(doc_id, _chunks(doc_id, 2))
    assert _count(doc_id) == 2

    chunks.replace(doc_id, [])
    assert chunks.list_for_document(doc_id) == []


def test_replace_for_a_missing_document_writes_nothing(store: PostgreSQLStore) -> None:
    with pytest.raises(ChunkDocumentMissingError):
        store.chunk_store().replace("chunk-missing", _chunks("chunk-missing", 1))
    assert _count("chunk-missing") == 0


def test_replace_refuses_a_chunk_of_another_document(store: PostgreSQLStore, doc_id: str) -> None:
    with pytest.raises(ValueError, match="belong"):
        store.chunk_store().replace(doc_id, _chunks("other", 1))


def test_chunk_text_is_reduced_to_base_forms(store: PostgreSQLStore, doc_id: str) -> None:
    store.chunk_store().replace(doc_id, _chunks(doc_id, 1))

    engine = create_engine(get_settings().postgres_url)
    with engine.connect() as conn:
        vector = conn.execute(
            text("SELECT search_vector::text FROM chunk WHERE document_id = :i"), {"i": doc_id}
        ).scalar_one()
    engine.dispose()

    assert "dziecko" in vector


def test_offsets_must_match_the_text(store: PostgreSQLStore, doc_id: str) -> None:
    bad = DocumentChunk(doc_id, 0, 0, 99, "dzieci", "https://example.invalid/a")

    with pytest.raises(IntegrityError, match="ck_chunk_offsets"):
        store.chunk_store().replace(doc_id, [bad])


def test_app_role_cannot_update_chunks(postgres_url: str) -> None:
    engine = create_engine(postgres_url)
    with engine.connect() as conn, pytest.raises(ProgrammingError, match="permission denied"):
        conn.execute(text("UPDATE chunk SET text = 'x'"))
    engine.dispose()


@pytest.fixture
def scratch(postgres_url: str) -> Iterator[ScratchDb]:
    with scratch_database("chunk") as db:
        yield db


def test_migration_up_down_up(scratch: ScratchDb) -> None:
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(REPO_ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", scratch.owner_url.replace("%", "%%"))
    engine = create_engine(scratch.owner_url)
    try:
        command.upgrade(cfg, REVISION)
        assert inspect(engine).has_table("chunk")
        command.downgrade(cfg, PREVIOUS)
        assert not inspect(engine).has_table("chunk")
        command.upgrade(cfg, REVISION)
        assert inspect(engine).has_table("chunk")
    finally:
        engine.dispose()

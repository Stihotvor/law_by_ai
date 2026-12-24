"""Full-text search column ``legal_document.search_vector`` (issue #85).

Marked ``integration``. The write tests use the shared test database and remove
their own rows. The migration tests use a scratch database. The offline SQL test
needs no database. ``search_vector`` is read with SQL.
"""

from __future__ import annotations

import io
import itertools
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from factories.scratch_db import ScratchDb, scratch_database
from sqlalchemy import create_engine, inspect, text

from config.settings import get_settings
from core.polish_text import query_groups
from plugins.relational_db import postgres, search
from plugins.relational_db.postgres import PostgreSQLStore

pytestmark = pytest.mark.integration

PREVIOUS_REVISION = "21c909dd73e4"
NEW_REVISION = "f3b8c1d52a47"
COLUMN = "search_vector"
INDEX = "ix_legal_document_search_vector"
TENANT = "fts"
REPO_ROOT = Path(__file__).resolve().parents[2]
LARGE_SIZE = 5_000_000
INSERT_OLD = text(
    "INSERT INTO legal_document "
    "(id, title, content, source, source_url, last_updated, is_processed) "
    "VALUES (:id, :title, :content, 'test', 'https://example.invalid/', now(), false)"
)

Save = Callable[..., str]
Lexemes = Callable[..., set[str]]


def _alembic_config(url: str, output: io.StringIO | None = None) -> Config:
    cfg = Config(str(REPO_ROOT / "alembic.ini"), output_buffer=output)
    cfg.set_main_option("script_location", str(REPO_ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    return cfg


def _document(**overrides: Any) -> dict[str, Any]:
    base = {
        "id": f"fts-{uuid.uuid4().hex}",
        "title": "Kodeks",
        "content": "dzieci",
        "source": "test",
        "source_url": "https://example.invalid/fts",
    }
    return {**base, **overrides}


@pytest.fixture
def store(postgres_url: str) -> Iterator[PostgreSQLStore]:
    plugin = PostgreSQLStore()
    plugin.initialize()
    yield plugin
    plugin.close()


@pytest.fixture
def save(store: PostgreSQLStore, owner_sql: Callable[..., list[Any]]) -> Iterator[Save]:
    """Save a document and delete every saved id after the test."""
    ids: list[str] = []

    def run(*, tenant: str | None = TENANT, **overrides: Any) -> str:
        document = _document(**overrides)
        ids.append(document["id"])
        return store.save_document(document, tenant_id=tenant)

    yield run
    owner_sql(TENANT, "DELETE FROM legal_document WHERE id = ANY(:ids)", ids=ids)


@pytest.fixture
def lexemes(owner_sql: Callable[..., list[Any]]) -> Lexemes:
    """Lexemes of a row's vector; ``weight="{a}"`` keeps the title ones only."""

    def run(doc_id: str, weight: str = "{a,b,c,d}") -> set[str]:
        rows = owner_sql(
            TENANT,
            'SELECT tsvector_to_array(ts_filter(search_vector, CAST(:w AS "char"[]))) '
            "FROM legal_document WHERE id = :id",
            w=weight,
            id=doc_id,
        )
        return set(rows[0][0])

    return run


@pytest.fixture
def scratch() -> Iterator[ScratchDb]:
    with scratch_database("fts85") as db:
        yield db


def _schema(url: str) -> tuple[bool, bool]:
    """Return whether the column and the index exist."""
    engine = create_engine(url, future=True)
    try:
        inspector = inspect(engine)
        columns = {c["name"] for c in inspector.get_columns("legal_document")}
        indexes = {i["name"] for i in inspector.get_indexes("legal_document")}
    finally:
        engine.dispose()
    return COLUMN in columns, INDEX in indexes


def test_upgrade_downgrade_and_upgrade(scratch: ScratchDb) -> None:
    cfg = _alembic_config(scratch.owner_url)
    command.upgrade(cfg, PREVIOUS_REVISION)

    command.upgrade(cfg, "head")
    assert _schema(scratch.owner_url) == (True, True)
    command.downgrade(cfg, "-1")
    assert _schema(scratch.owner_url) == (False, False)
    command.upgrade(cfg, "head")
    assert _schema(scratch.owner_url) == (True, True)


def test_old_rows_get_a_vector(scratch: ScratchDb) -> None:
    cfg = _alembic_config(scratch.owner_url)
    command.upgrade(cfg, PREVIOUS_REVISION)
    engine = create_engine(scratch.owner_url, future=True)
    try:
        with engine.begin() as conn:
            conn.execute(INSERT_OLD, {"id": "old-1", "title": "a", "content": "dziecko"})
            conn.execute(INSERT_OLD, {"id": "old-2", "title": "b", "content": ""})

        command.upgrade(cfg, NEW_REVISION)

        with engine.connect() as conn:
            nulls = conn.execute(
                text("SELECT count(*) FROM legal_document WHERE search_vector IS NULL")
            ).scalar_one()
            matches = conn.execute(
                text(
                    "SELECT id FROM legal_document "
                    "WHERE search_vector @@ plainto_tsquery('simple', 'dziecko')"
                )
            ).scalars()
            assert list(matches) == ["old-1"]
        assert nulls == 0
    finally:
        engine.dispose()


def test_offline_upgrade_emits_schema_and_comment() -> None:
    output = io.StringIO()
    cfg = _alembic_config(get_settings().postgres_owner_url, output)

    command.upgrade(cfg, f"{PREVIOUS_REVISION}:{NEW_REVISION}", sql=True)

    sql = output.getvalue()
    assert "ADD COLUMN search_vector TSVECTOR" in sql
    assert f"CREATE INDEX {INDEX} ON legal_document USING gin" in sql
    assert "-- Existing rows are not filled" in sql


def test_new_document_stores_base_forms(save: Save, lexemes: Lexemes) -> None:
    doc_id = save(title="Kodeks", content="dzieci")

    assert "dziecko" in lexemes(doc_id)
    assert "kodeks" in lexemes(doc_id, "{a}")
    assert "dziecko" not in lexemes(doc_id, "{a}")


def test_title_only_update_keeps_content_terms(
    store: PostgreSQLStore, save: Save, lexemes: Lexemes
) -> None:
    doc_id = save(title="Kodeks", content="dzieci")

    store.update_document(doc_id, {"title": "Ustawa"}, tenant_id=TENANT)

    found = lexemes(doc_id)
    assert {"ustawa", "dziecko"} <= found
    assert "kodeks" not in found


def test_upsert_of_an_existing_row_refreshes_the_vector(save: Save, lexemes: Lexemes) -> None:
    doc_id = save(content="dzieci")

    save(id=doc_id, content="podatek")

    found = lexemes(doc_id)
    assert "podatek" in found
    assert "dziecko" not in found


def test_very_large_document(save: Save, owner_sql: Callable[..., list[Any]]) -> None:
    # Unknown 9-letter words: far more distinct terms than the index budget holds.
    words = ("zq" + "".join(p) for p in itertools.product("bcdfgjklmn", repeat=7))
    content = " ".join(itertools.islice(words, LARGE_SIZE // 10 + 1))[:LARGE_SIZE]
    assert len(content) == LARGE_SIZE

    doc_id = save(content=content)

    rows = owner_sql(
        TENANT,
        "SELECT search_vector IS NOT NULL FROM legal_document WHERE id = :id",
        id=doc_id,
    )
    assert rows[0][0] is True


def test_analyser_failure_stops_the_write(
    monkeypatch: pytest.MonkeyPatch,
    store: PostgreSQLStore,
    save: Save,
    lexemes: Lexemes,
) -> None:
    doc_id = save(title="Kodeks")
    before = store.get_document(doc_id, tenant_id=TENANT)
    vector = lexemes(doc_id)

    def fail(title: str, content: str) -> tuple[str, str]:
        raise RuntimeError("analyser failed")

    monkeypatch.setattr(search, "index_terms", fail)
    new_id = f"fts-{uuid.uuid4().hex}"

    with pytest.raises(RuntimeError, match="analyser failed"):
        save(id=new_id)
    with pytest.raises(RuntimeError, match="analyser failed"):
        store.update_document(doc_id, {"title": "Ustawa"}, tenant_id=TENANT)

    assert store.get_document(new_id, tenant_id=TENANT) is None
    assert store.get_document(doc_id, tenant_id=TENANT) == before
    assert lexemes(doc_id) == vector


# --- search_documents ---------------------------------------------------------


def _word() -> str:
    """A word of letters that no other row holds."""
    return "zq" + uuid.uuid4().hex.translate(str.maketrans("0123456789abcdef", "bcdfghjklmnprstw"))


def _found(store: PostgreSQLStore, query: str, tenant: str | None = TENANT) -> list[str]:
    hits = store.search_documents(query, limit=1000, tenant_id=tenant)
    return [hit["id"] for hit in hits]


def test_inflected_forms_match(store: PostgreSQLStore, save: Save) -> None:
    doc_id = save(tenant=None, content="dziecko")

    assert doc_id in _found(store, "dzieci")


def test_ambiguous_word_matches_each_base_form(store: PostgreSQLStore, save: Save) -> None:
    ids = {save(content=word) for word in ("rok", "lato", "lata\u0107")}

    assert ids <= set(_found(store, "lata"))


def test_words_are_joined_with_and_forms_with_or(store: PostgreSQLStore, save: Save) -> None:
    both = save(content="rok dziecko")
    one = save(content="lato")

    assert set(_found(store, "dzieci lata")) & {both, one} == {both}


def test_unknown_words_and_numbers_match(store: PostgreSQLStore, save: Save) -> None:
    doc_id = save(content="PESEL 2024")

    assert doc_id in _found(store, "pesel 2024")


def test_rank_then_newer_then_id(store: PostgreSQLStore, save: Save) -> None:
    word = _word()
    prefix = f"fts-{uuid.uuid4().hex}"
    older, newer = "2024-01-01T00:00:00+00:00", "2025-01-01T00:00:00+00:00"
    save(id=f"{prefix}-long", content=f"{word} " + "podatek " * 200, last_updated=newer)
    save(id=f"{prefix}-c", content=word, last_updated=older)
    save(id=f"{prefix}-b", content=word, last_updated=newer)
    save(id=f"{prefix}-a", content=word, last_updated=older)

    assert _found(store, word) == [f"{prefix}-{end}" for end in ("b", "a", "c", "long")]


def test_tenant_read_rules(store: PostgreSQLStore, save: Save) -> None:
    word = _word()
    own = save(tenant="fts-a", content=word)
    save(tenant="fts-b", content=word)
    shared = save(tenant=None, content=word)

    assert set(_found(store, word, "fts-a")) == {own, shared}
    assert _found(store, word, None) == [shared]


def test_tenant_filter_applies_before_the_limit(store: PostgreSQLStore, save: Save) -> None:
    word = _word()
    own = save(tenant="fts-a", content=word, last_updated="2024-01-01T00:00:00+00:00")
    save(tenant="fts-b", content=word, last_updated="2025-01-01T00:00:00+00:00")

    hits = store.search_documents(word, limit=1, tenant_id="fts-a")

    assert [hit["id"] for hit in hits] == [own]


def test_search_uses_the_gin_index(store: PostgreSQLStore, postgres_url: str) -> None:
    stmt = postgres._search_stmt(query_groups("dzieci lata"), TENANT, 10)
    engine = create_engine(postgres_url, future=True)
    try:
        compiled = stmt.compile(engine)
        with engine.begin() as conn:
            conn.execute(text("SET LOCAL enable_seqscan = off"))
            plan = conn.exec_driver_sql(f"EXPLAIN {compiled}", compiled.params).scalars().all()
    finally:
        engine.dispose()

    assert INDEX in "\n".join(plan)

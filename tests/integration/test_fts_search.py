"""Full-text search column ``legal_document.search_vector`` (issue #85).

Marked ``integration``. The write tests use the shared test database and remove
their own rows. The migration tests use a scratch database. The offline SQL test
needs no database. ``search_vector`` is read with SQL.
"""

from __future__ import annotations

import io
import itertools
import logging
import time
import unicodedata
import uuid
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import morfeusz2
import pytest
from alembic import command
from alembic.config import Config
from factories.scratch_db import ScratchDb, scratch_database
from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from config.settings import get_settings
from core import polish_text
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
    "VALUES (:id, :title, :content, 'test', 'https://example.invalid/' || CAST(:id AS varchar), "
    "now(), false)"
)
INSERT_MANY = text(
    "INSERT INTO legal_document (id, title, content, source, source_url, source_url_norm, "
    "last_updated, is_processed, tenant_id, search_vector) "
    "SELECT 'plan-' || n, 't', repeat('c ', 200), 'test', 'https://example.invalid/' || n, "
    "'https://example.invalid/' || n, "
    "now(), false, :t, "
    "to_tsvector('simple', 'word' || n) FROM generate_series(1, 3000) AS n"
)

Save = Callable[..., str]
Lexemes = Callable[..., set[str]]


def _alembic_config(url: str, output: io.StringIO | None = None) -> Config:
    cfg = Config(str(REPO_ROOT / "alembic.ini"), output_buffer=output)
    cfg.set_main_option("script_location", str(REPO_ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    return cfg


def _document(**overrides: Any) -> dict[str, Any]:
    doc_id = f"fts-{uuid.uuid4().hex}"
    base = {
        "id": doc_id,
        "title": "Kodeks",
        "content": "dzieci",
        "source": "test",
        "source_url": f"https://example.invalid/fts/{doc_id}",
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

    command.upgrade(cfg, NEW_REVISION)
    assert _schema(scratch.owner_url) == (True, True)
    command.downgrade(cfg, PREVIOUS_REVISION)
    assert _schema(scratch.owner_url) == (False, False)
    command.upgrade(cfg, NEW_REVISION)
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


def test_search_uses_the_gin_index(owner_url: str) -> None:
    """The match in ``search_document_ids`` reads the GIN index when a tenant has many rows.

    The store calls that function, and EXPLAIN does not show the plan inside it, so the test
    explains the function body.
    """
    engine = create_engine(owner_url, future=True)
    try:
        with engine.connect() as conn:  # never committed: the rows go away with the rollback
            conn.execute(text("SELECT set_config('app.current_tenant', :t, true)"), {"t": TENANT})
            conn.execute(INSERT_MANY, {"t": TENANT})
            # Rows of other tests wait in the pending list of the index and raise its cost.
            conn.execute(text("SELECT gin_clean_pending_list(CAST(:i AS regclass))"), {"i": INDEX})
            conn.execute(text("ANALYZE legal_document"))
            body = conn.execute(
                text("SELECT prosrc FROM pg_proc WHERE proname = 'search_document_ids'")
            ).scalar_one()
            query = "(plainto_tsquery('simple', 'dziecko') && plainto_tsquery('simple', 'rok'))"
            sql = "EXPLAIN " + body.replace("$1::tsquery", query)
            plan = conn.exec_driver_sql(sql).scalars().all()
    finally:
        engine.dispose()

    assert query not in body
    assert INDEX in "\n".join(plan)


# --- QA cases (docs/design/polish-full-text-search/qa/cases.md) ----------------


def test_qa_002_base_form_matches_inflected(store: PostgreSQLStore, save: Save) -> None:
    doc_id = save(content="Zasiłek na dzieci")

    assert doc_id in _found(store, "dziecko")


def test_qa_004_every_word_and_number_must_match(store: PostgreSQLStore, save: Save) -> None:
    d1 = save(content="Numer PESEL wydany w 2024")
    d2 = save(content="Numer NIP wydany w 2023")

    assert set(_found(store, "pesel 2024")) & {d1, d2} == {d1}


def test_qa_007_operator_characters_are_harmless(store: PostgreSQLStore, save: Save) -> None:
    doc_id = save(tenant="fts-b", content="dziecko")

    hits = _found(store, "dziecko' | !x & (y):* ; DROP TABLE legal_document; --", "fts-a")

    assert hits == []
    assert store.get_document(doc_id, tenant_id="fts-b") is not None


@pytest.mark.parametrize(
    ("content", "query"),
    [
        ("dziecko", "dzieci dzieci dzieci"),
        (" ".join(str(n) for n in range(1, 33)), " ".join(str(n) for n in range(1, 34))),
        ("a" * 65, "a" * 65),
        (unicodedata.normalize("NFD", "dzie\u00adcko śpi"), "dzieci śpi"),
    ],
    ids=["qa_009_repeat", "qa_010_cap", "qa_011_long_word", "qa_012_soft_hyphen_nfd"],
)
def test_qa_009_to_012_query_text(
    store: PostgreSQLStore, save: Save, content: str, query: str
) -> None:
    doc_id = save(content=content)

    assert _found(store, query).count(doc_id) == 1


def test_qa_013_agglutinated_parts_are_dropped(store: PostgreSQLStore, save: Save) -> None:
    d1 = save(content="Byłbym w domu")
    d2 = save(content="Może by poszedł")

    assert set(_found(store, "byłbym")) & {d1, d2} == {d1}


def test_qa_014_title_match_ranks_first(store: PostgreSQLStore, save: Save) -> None:
    other = " ".join(_word() for _ in range(10))
    d1 = save(title="Dziecko", content=f"{other} kodeks", last_updated="2024-01-01T00:00:00+00:00")
    d2 = save(title="Kodeks", content=f"{other} dziecko", last_updated="2025-01-01T00:00:00+00:00")

    assert [i for i in _found(store, "dzieci") if i in (d1, d2)] == [d1, d2]


def test_qa_018_019_update_replaces_terms(store: PostgreSQLStore, save: Save) -> None:
    doc_id = save(title="Ulga", content="pies")

    store.update_document(doc_id, {"content": "dziecko"}, tenant_id=TENANT)

    assert doc_id in _found(store, "dzieci")
    assert doc_id not in _found(store, "psy")


def test_qa_020_title_update_is_searchable(store: PostgreSQLStore, save: Save) -> None:
    doc_id = save(title="Ulga", content="dziecko")

    store.update_document(doc_id, {"title": "Podatek"}, tenant_id=TENANT)

    assert doc_id in _found(store, "podatki dzieci")


def test_qa_021_foreign_update_keeps_terms(store: PostgreSQLStore, save: Save) -> None:
    doc_id = save(tenant="fts-b", content="dziecko")

    with pytest.raises(postgres.StoreDocumentNotFoundError):
        store.update_document(doc_id, {"content": "kot"}, tenant_id="fts-a")

    assert doc_id in _found(store, "dzieci", "fts-b")


def test_qa_022_maximum_size_is_searchable(store: PostgreSQLStore, save: Save) -> None:
    content = ("dziecko " * (LARGE_SIZE // 8 + 1))[:LARGE_SIZE]

    doc_id = save(content=content)

    assert doc_id in _found(store, "dzieci")


def test_qa_023_distinct_words_warn_and_stay_searchable(
    store: PostgreSQLStore, save: Save, caplog: pytest.LogCaptureFixture
) -> None:
    content = " ".join(f"w{n:06d}" for n in range(1, 625_002))[:LARGE_SIZE]

    with caplog.at_level(logging.WARNING, logger="core.polish_text"):
        doc_id = save(title="Rejestr", content=content)

    assert "budget" in caplog.text
    assert doc_id in _found(store, "w000001")


def _old_database(scratch: ScratchDb, contents: list[str]) -> Config:
    """Migrate to the revision before the change and insert one row per content."""
    cfg = _alembic_config(scratch.owner_url)
    command.upgrade(cfg, PREVIOUS_REVISION)
    engine = create_engine(scratch.owner_url, future=True)
    try:
        with engine.begin() as conn:
            for number, content in enumerate(contents):
                conn.execute(INSERT_OLD, {"id": f"old-{number}", "title": "t", "content": content})
    finally:
        engine.dispose()
    return cfg


def _scratch_rows(scratch: ScratchDb, sql: str) -> list[tuple[Any, ...]]:
    engine = create_engine(scratch.owner_url, future=True)
    try:
        with engine.connect() as conn:
            return [tuple(row) for row in conn.execute(text(sql))]
    finally:
        engine.dispose()


def test_qa_024_old_documents_are_searchable(scratch: ScratchDb) -> None:
    large = ("dziecko " * (LARGE_SIZE // 8 + 1))[:LARGE_SIZE]
    cfg = _old_database(scratch, ["dziecko", "dziecko", large])

    command.upgrade(cfg, "head")

    engine = create_engine(scratch.app_url, future=True)
    try:
        with Session(engine) as session:
            stmt = postgres._search_stmt(query_groups("dzieci"), None, 10)
            found = {row.id for row in session.execute(stmt).scalars()}
    finally:
        engine.dispose()
    assert found == {"old-0", "old-1", "old-2"}


def test_qa_025_round_trip_keeps_documents(scratch: ScratchDb) -> None:
    cfg = _old_database(scratch, ["dziecko", "Zasiłek na dzieci"])
    sql = "SELECT id, title, content FROM legal_document ORDER BY id"
    before = _scratch_rows(scratch, sql)

    command.upgrade(cfg, NEW_REVISION)
    command.downgrade(cfg, "-1")
    command.upgrade(cfg, NEW_REVISION)

    assert len(before) == 2
    assert _scratch_rows(scratch, sql) == before


def test_qa_026_migration_lock_timeout(scratch: ScratchDb) -> None:
    cfg = _old_database(scratch, [])
    engine = create_engine(scratch.owner_url, future=True)
    try:
        with engine.connect() as holder:
            # The server ends a holder after 30 s, so a missing timeout cannot hang the run.
            holder.execute(text("SET idle_in_transaction_session_timeout = '30s'"))
            holder.execute(text("LOCK TABLE legal_document IN ACCESS EXCLUSIVE MODE"))
            started = time.monotonic()
            with pytest.raises(OperationalError, match="lock timeout"):
                command.upgrade(cfg, "head")
            elapsed = time.monotonic() - started
            holder.rollback()
    finally:
        engine.dispose()

    assert 4 <= elapsed <= 15
    assert _scratch_rows(scratch, "SELECT version_num FROM alembic_version") == [
        (PREVIOUS_REVISION,)
    ]


def _delay_search(conn: Any, cursor: Any, statement: str, parameters: Any, *rest: Any) -> Any:
    """Make the search statement slower than the timeout on any server."""
    if "ts_rank" in statement:
        statement = statement.replace(
            "FROM legal_document", "FROM legal_document, (SELECT pg_sleep(0.5)) AS _slow", 1
        )
    return statement, parameters


def test_qa_029_search_statement_timeout(
    monkeypatch: pytest.MonkeyPatch,
    store: PostgreSQLStore,
    owner_sql: Callable[..., list[Any]],
) -> None:
    prefix = f"fts-qa029-{uuid.uuid4().hex}"
    try:
        owner_sql(
            TENANT,
            "INSERT INTO legal_document (id, title, content, source, source_url, "
            "source_url_norm, last_updated, is_processed, tenant_id, search_vector) "
            "VALUES (:p, 't', 'dziecko', 'test', 'https://x.invalid/' || CAST(:p AS varchar), "
            "'https://x.invalid/' || CAST(:p AS varchar), now(), "
            "false, :t, to_tsvector('simple', 'dziecko'))",
            p=prefix,
            t=TENANT,
        )
        monkeypatch.setenv("DOCUMENTS_SEARCH_STATEMENT_TIMEOUT_MS", "50")

        event.listen(store._engine, "before_cursor_execute", _delay_search, retval=True)
        try:
            with pytest.raises(postgres.StoreQueryTimedOutError):
                store.search_documents("dzieci", tenant_id=TENANT)
        finally:
            event.remove(store._engine, "before_cursor_execute", _delay_search)
    finally:
        owner_sql(TENANT, "DELETE FROM legal_document WHERE starts_with(id, :p)", p=prefix)


def test_qa_032_migration_fails_without_analyser(
    monkeypatch: pytest.MonkeyPatch, scratch: ScratchDb
) -> None:
    cfg = _old_database(scratch, ["dziecko", "dzieci"])

    def broken(**_: object) -> None:
        raise RuntimeError("no dictionary")

    monkeypatch.setattr(morfeusz2, "Morfeusz", broken)
    monkeypatch.setattr(polish_text, "_analyser", None)
    polish_text._cached_forms.cache_clear()

    with pytest.raises(RuntimeError, match="no dictionary"):
        command.upgrade(cfg, "head")

    assert _schema(scratch.owner_url) == (False, False)
    assert _scratch_rows(scratch, "SELECT version_num FROM alembic_version") == [
        (PREVIOUS_REVISION,)
    ]


def test_qa_034_concurrent_saves_and_searches(
    monkeypatch: pytest.MonkeyPatch,
    store: PostgreSQLStore,
    save: Save,
    owner_sql: Callable[..., list[Any]],
) -> None:
    monkeypatch.setattr(polish_text, "_analyser", None)
    polish_text._cached_forms.cache_clear()
    source = f"qa034-{uuid.uuid4().hex}"

    def work(_: int) -> None:
        for _number in range(10):
            save(source=source, content="dziecko")
            store.search_documents("dzieci", tenant_id=TENANT)

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(work, range(8)))

    rows = owner_sql(TENANT, "SELECT count(*) FROM legal_document WHERE source = :s", s=source)
    assert rows[0][0] == 80


def test_qa_038_documents_filter_is_not_full_text(store: PostgreSQLStore, save: Save) -> None:
    source = f"qa038-{uuid.uuid4().hex}"
    save(source=source, title="Prawa dziecko", content="Treść")

    assert store.list_documents(query="dzieci", source=source, tenant_id=TENANT).total == 0

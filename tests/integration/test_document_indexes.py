"""Index on ``legal_document (tenant_id, source)`` and the queries that use it (issue #375).

Marked ``integration``. The plan tests add rows in a transaction that is rolled back.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from factories.scratch_db import scratch_database
from sqlalchemy import Connection, create_engine, text

from core.documents import MAX_SOURCES
from plugins.relational_db import postgres
from plugins.relational_db.sources import list_sources_stmt

pytestmark = pytest.mark.integration

REPO_ROOT = Path(__file__).resolve().parents[2]
BEFORE, REVISION = "e7b39c60d1f4", "a2c5e81f7d36"
INDEX = "ix_legal_document_tenant_source"
ROWS, SOURCES = 4000, 20
INSERT = text(
    "INSERT INTO legal_document (id, title, content, source, source_url, source_url_norm, "
    "last_updated, is_processed, tenant_id) "
    "SELECT :p || n, 't', repeat('c ', 200), :p || (n % :sources), "
    "'https://example.invalid/' || CAST(:p AS varchar) || n, "
    "'https://example.invalid/' || CAST(:p AS varchar) || n, "
    "now(), false, :t FROM generate_series(1, :rows) AS n"
)


@pytest.fixture
def tenant() -> str:
    return f"index-{uuid.uuid4().hex}"


@pytest.fixture
def conn(owner_url: str, tenant: str) -> Iterator[Connection]:
    """Owner connection that never commits; no other test sees the rows."""
    engine = create_engine(owner_url, future=True)
    with engine.connect() as connection:
        connection.execute(text("SELECT set_config('app.current_tenant', :t, true)"), {"t": tenant})
        yield connection
        connection.rollback()
    engine.dispose()


def _add(conn: Connection, prefix: str, tenant: str | None, rows: int, sources: int) -> None:
    conn.execute(INSERT, {"p": prefix, "t": tenant, "rows": rows, "sources": sources})


def _plan(conn: Connection, stmt: Any) -> dict[str, Any]:
    compiled = stmt.compile(conn.engine)
    rows = conn.exec_driver_sql(
        f"EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) {compiled}", compiled.params
    ).scalar_one()
    plan = json.loads(rows) if isinstance(rows, str) else rows
    return plan[0]["Plan"]


def test_sources_are_sorted_and_distinct_for_own_and_shared_rows(
    conn: Connection, tenant: str
) -> None:
    conn.execute(text("DELETE FROM legal_document"))
    _add(conn, "0b-", tenant, 6, 3)
    _add(conn, "0a-", None, 4, 2)
    _add(conn, "0c-", f"{tenant}-other", 2, 1)

    own = list(conn.execute(list_sources_stmt(tenant)).scalars())
    shared = list(conn.execute(list_sources_stmt(None)).scalars())

    assert own == ["0a-0", "0a-1", "0b-0", "0b-1", "0b-2"]
    assert shared == ["0a-0", "0a-1"]


def test_sources_are_capped_and_an_empty_table_gives_none(conn: Connection, tenant: str) -> None:
    conn.execute(text("DELETE FROM legal_document"))
    assert list(conn.execute(list_sources_stmt(tenant)).scalars()) == []

    _add(conn, "0-", tenant, MAX_SOURCES + 5, MAX_SOURCES + 5)

    assert len(list(conn.execute(list_sources_stmt(tenant)).scalars())) == MAX_SOURCES


def test_source_list_reads_an_index_and_not_the_rows(conn: Connection, tenant: str) -> None:
    _add(conn, "0o-", tenant, ROWS, SOURCES)
    _add(conn, "0s-", None, ROWS, SOURCES)
    conn.execute(text("ANALYZE legal_document"))

    plan = _plan(conn, list_sources_stmt(tenant))

    assert INDEX in json.dumps(plan)
    assert "Seq Scan" not in json.dumps(plan)
    # Both groups hold 8000 rows on more than 400 pages; the jumps read a few pages each.
    assert plan["Shared Hit Blocks"] + plan["Shared Read Blocks"] < 400


def test_source_filter_uses_the_index(conn: Connection, tenant: str) -> None:
    _add(conn, "0o-", tenant, ROWS, SOURCES)
    _add(conn, "0s-", None, ROWS, SOURCES)
    conn.execute(text("ANALYZE legal_document"))

    preds = postgres._list_predicates("", "0o-1", None, tenant)

    assert INDEX in json.dumps(_plan(conn, postgres._list_rows_stmt(preds, 0, 20)))


def test_migration_up_down_and_up() -> None:
    with scratch_database("docidx") as db:
        cfg = Config(str(REPO_ROOT / "alembic.ini"))
        cfg.set_main_option("script_location", str(REPO_ROOT / "migrations"))
        cfg.set_main_option("sqlalchemy.url", db.owner_url.replace("%", "%%"))
        engine = create_engine(db.owner_url, future=True)
        valid = text("SELECT indisvalid FROM pg_index WHERE indexrelid = to_regclass(:i)")
        try:
            for _ in range(2):
                command.upgrade(cfg, REVISION)
                with engine.connect() as connection:
                    assert connection.execute(valid, {"i": INDEX}).scalar() is True
                command.downgrade(cfg, BEFORE)
                with engine.connect() as connection:
                    assert connection.execute(valid, {"i": INDEX}).scalar() is None
        finally:
            engine.dispose()

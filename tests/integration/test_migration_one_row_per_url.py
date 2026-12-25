"""Migration d3f18a7c4b20: duplicate source URLs are archived, then a unique index guards them.

Marked ``integration``: runs Alembic against a scratch database (``mig318_<hex>``).
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from factories.scratch_db import TENANT_SQL, ScratchDb, scratch_database
from sqlalchemy import Engine, create_engine, inspect, text
from sqlalchemy.exc import IntegrityError

from plugins.relational_db.postgres import SOURCE_URL_INDEX

pytestmark = pytest.mark.integration

PREVIOUS_REVISION = "c9e1f4a7d230"
NEW_REVISION = "d3f18a7c4b20"
ARCHIVE = "legal_document_duplicate"
REPO_ROOT = Path(__file__).resolve().parents[2]
INSERT_OLD = text(
    "INSERT INTO legal_document (id, title, content, source, source_url, last_updated, metadata, "
    "is_processed, tenant_id, status, doc_type, jurisdiction, area, search_vector) "
    "VALUES (:id, 't ' || CAST(:id AS varchar), 'c ' || CAST(:id AS varchar), "
    "'test', :url, :day, '{\"k\": 1}', true, :tenant, "
    ":status, 'Ustawa', 'PL', 'family', to_tsvector('simple', CAST(:id AS varchar)))"
)
ALL_COLUMNS = (
    "id, title, content, source, source_url, last_updated, metadata, is_processed, "
    "tenant_id, status, doc_type, jurisdiction, area, search_vector::text"
)
# id, URL, day, tenant, status. The kept row of each group is marked.
ROWS = [
    ("s-old", "https://x.pl/a/", 1, None, "approved"),
    ("s-mid", "https://X.pl/a?utm_source=m", 2, None, "needs_review"),
    ("s-new", "https://x.pl/a", 3, None, "needs_review"),  # kept
    ("tie-1", "https://x.pl/tie", 1, None, "approved"),
    ("tie-2", "https://x.pl/tie", 1, None, "approved"),  # kept: equal dates, highest id
    ("a-old", "https://x.pl/a", 1, "a", "approved"),
    ("a-new", "https://x.pl/a", 2, "a", "approved"),  # kept
    ("b-one", "https://x.pl/a", 1, "b", "approved"),  # kept: another tenant
    ("blank-1", "", 1, None, "approved"),  # kept: an empty URL names no document
    ("blank-2", " ", 2, None, "approved"),  # kept
]
KEPT = {"s-new", "tie-2", "a-new", "b-one", "blank-1", "blank-2"}
# Derived rows of every document: a chunk and a link.
INSERT_CHUNK = text(
    "INSERT INTO chunk (document_id, position, start_offset, end_offset, text, source_url, "
    "search_vector) VALUES (:id, 0, 0, 1, 'c', 'u', ''::tsvector)"
)
INSERT_LINK = text(
    "INSERT INTO document_link (document_id, position, source_key, relationship, reason, quote) "
    "VALUES (:id, 0, 'DU/2024/1', 'CITES', 'unknown', 'q')"
)
REJECTED_URL = "https://x.pl/a"
INSERT_REJECTED = text(
    "INSERT INTO rejected_document (document_id, source_url, source_url_norm, "
    "admin, rejected_at) VALUES ('gone', :url, :url, 'admin@example.com', now())"
)
ARCHIVED = {"s-old": "s-new", "s-mid": "s-new", "tie-1": "tie-2", "a-old": "a-new"}


@pytest.fixture
def scratch() -> Iterator[ScratchDb]:
    with scratch_database("mig318") as db:
        yield db


@pytest.fixture
def cfg(scratch: ScratchDb) -> Config:
    """Alembic config of the scratch database, at the previous revision."""
    config = Config(str(REPO_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(REPO_ROOT / "migrations"))
    config.set_main_option("sqlalchemy.url", scratch.owner_url.replace("%", "%%"))
    command.upgrade(config, PREVIOUS_REVISION)
    return config


@pytest.fixture
def owner(scratch: ScratchDb, cfg: Config) -> Iterator[Engine]:
    """Owner engine; the old schema holds ``ROWS``."""
    engine = create_engine(scratch.owner_url, future=True)
    with engine.begin() as conn:
        for doc_id, url, day, tenant, status in ROWS:
            params = {"id": doc_id, "url": url, "tenant": tenant, "status": status}
            conn.execute(INSERT_OLD, {**params, "day": f"2026-01-0{day}T00:00:00Z"})
            # Row level security is forced on both tables, so the owner needs the tenant too.
            conn.execute(text(TENANT_SQL), {"tenant": tenant or ""})
            conn.execute(INSERT_CHUNK, {"id": doc_id})
            conn.execute(INSERT_LINK, {"id": doc_id})
        conn.execute(INSERT_REJECTED, {"url": REJECTED_URL})
        conn.execute(text("DELETE FROM graph_sync"))
    yield engine
    engine.dispose()


def _all(engine: Engine, sql: str) -> list[tuple[Any, ...]]:
    with engine.connect() as conn:
        return [tuple(row) for row in conn.execute(text(sql))]


def _documents(engine: Engine, table: str = "legal_document") -> dict[str, tuple[Any, ...]]:
    return {row[0]: row for row in _all(engine, f"SELECT {ALL_COLUMNS} FROM {table}")}  # noqa: S608


def test_upgrade_keeps_the_newest_row_and_archives_the_others(owner: Engine, cfg: Config) -> None:
    before = _documents(owner)

    command.upgrade(cfg, NEW_REVISION)

    kept, archived = _documents(owner), _documents(owner, ARCHIVE)
    assert set(kept) == KEPT
    assert set(archived) == set(ARCHIVED)
    assert {**kept, **archived} == before  # no value of any row changed
    links = dict(_all(owner, f"SELECT id, kept_document_id FROM {ARCHIVE}"))  # noqa: S608
    assert links == ARCHIVED


def test_nothing_derived_is_left_of_a_removed_row(owner: Engine, cfg: Config) -> None:
    command.upgrade(cfg, NEW_REVISION)

    for table in ("chunk", "document_link"):
        left: set[str] = set()
        with owner.begin() as conn:
            for tenant in ("", "a", "b"):
                conn.execute(text(TENANT_SQL), {"tenant": tenant})
                left |= set(conn.execute(text(f"SELECT document_id FROM {table}")).scalars())  # noqa: S608
        assert left == KEPT
    # The graph sync removes the graph data of the queued documents.
    assert {row[0] for row in _all(owner, "SELECT document_id FROM graph_sync")} == set(ARCHIVED)
    assert _all(owner, "SELECT source_url_norm FROM rejected_document") == [(REJECTED_URL,)]


def test_downgrade_restores_every_row(owner: Engine, cfg: Config) -> None:
    before = _documents(owner)
    command.upgrade(cfg, NEW_REVISION)

    command.downgrade(cfg, PREVIOUS_REVISION)

    # is_processed (column 7) is false for a restored row: its chunks are gone.
    expected = {
        i: (*row[:7], False, *row[8:]) if i in ARCHIVED else row for i, row in before.items()
    }
    assert _documents(owner) == expected
    inspector = inspect(owner)
    assert not inspector.has_table(ARCHIVE)
    assert "source_url_norm" not in {c["name"] for c in inspector.get_columns("legal_document")}

    command.upgrade(cfg, NEW_REVISION)
    assert set(_documents(owner)) == KEPT


@pytest.mark.parametrize(
    ("url", "tenant", "allowed"),
    [
        ("https://x.pl/a", None, False),
        ("https://x.pl/a", "a", False),
        ("https://x.pl/a", "c", True),
        ("https://x.pl/z", None, True),
        ("", None, True),
    ],
)
def test_index_guards_one_row_per_tenant_and_url(
    owner: Engine, cfg: Config, url: str, tenant: str | None, allowed: bool
) -> None:
    command.upgrade(cfg, NEW_REVISION)
    insert = text(
        "INSERT INTO legal_document (id, title, content, source, source_url, source_url_norm, "
        "last_updated, is_processed, tenant_id) "
        "VALUES ('new', 't', 'c', 's', :url, :url, now(), false, :tenant)"
    )

    if allowed:
        with owner.begin() as conn:
            conn.execute(insert, {"url": url, "tenant": tenant})
    else:
        with pytest.raises(IntegrityError, match=SOURCE_URL_INDEX), owner.begin() as conn:
            conn.execute(insert, {"url": url, "tenant": tenant})


def test_offline_script_does_not_merge_rows(cfg: Config, capsys: pytest.CaptureFixture) -> None:
    command.upgrade(cfg, f"{PREVIOUS_REVISION}:{NEW_REVISION}", sql=True)

    sql = capsys.readouterr().out
    assert "-- Rows are not filled or merged" in sql
    assert "DELETE FROM" not in sql
    assert "SET NOT NULL" in sql

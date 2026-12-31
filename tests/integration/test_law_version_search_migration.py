"""Migration of ``law_version.search_vector`` in a scratch database.

Skipped if PostgreSQL is unreachable.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from factories.scratch_db import ScratchDb, scratch_database, tenant_sql

pytestmark = pytest.mark.integration

REPO_ROOT = Path(__file__).resolve().parents[2]
PREVIOUS = "f1b4c8d2a6e9"
REVISION = "a6c3e9f1b5d8"
TENANT = "t-law"
SEED = (
    "INSERT INTO law_version (law_key, recorded_at, article, position, valid_from, "
    "known_until, content, status, source, start_basis, location) VALUES "
    "('ZZ/2000/1', now(), '1', 0, '2020-01-01', '2022-01-01', "
    "'Roszczenia przedawniają się.', 'verified', '', 'unknown', 'Terminy'), "
    "('ZZ/2000/1', now(), '2', 0, '2020-01-01', '2022-01-01', "
    "NULL, 'verified', '', 'unknown', '')"
)
ROWS = "SELECT to_jsonb(v) - 'search_vector' FROM law_version v ORDER BY article"
FOUND = (
    "SELECT article FROM law_version WHERE search_vector @@ "
    "to_tsquery('simple', 'roszczenie & termin')"
)
RIGHTS = (
    "SELECT has_table_privilege('lawbyai_app', 'law_version', 'UPDATE'), "
    "has_table_privilege('lawbyai_app', 'law_version', 'DELETE')"
)


def _alembic_config() -> Config:
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(REPO_ROOT / "migrations"))
    return cfg


def _sql(db: ScratchDb, sql: str) -> list[tuple[object, ...]]:
    return [tuple(row) for row in tenant_sql(db.owner_url, TENANT, sql)]


@pytest.fixture
def scratch(postgres_url: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[ScratchDb]:
    """Database at the previous revision with one article and one absent article."""
    with scratch_database("miglawwords") as db:
        monkeypatch.setenv("POSTGRES_URL", db.app_url)
        monkeypatch.setenv("POSTGRES_OWNER_URL", db.owner_url)
        command.upgrade(_alembic_config(), PREVIOUS)
        _sql(db, SEED)
        yield db


def test_upgrade_fills_stored_rows_and_changes_nothing_else(scratch: ScratchDb) -> None:
    before = _sql(scratch, ROWS)

    command.upgrade(_alembic_config(), REVISION)

    assert _sql(scratch, ROWS) == before
    assert _sql(scratch, FOUND) == [("1",)]
    assert _sql(scratch, RIGHTS) == [(False, False)]

    command.downgrade(_alembic_config(), PREVIOUS)

    assert _sql(scratch, ROWS) == before

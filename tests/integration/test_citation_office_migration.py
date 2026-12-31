"""Migration of the office note columns of ``citation`` in a scratch database.

Skipped if PostgreSQL is unreachable.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from factories.scratch_db import ScratchDb, scratch_database, tenant_sql
from sqlalchemy.exc import DBAPIError

pytestmark = pytest.mark.integration

REPO_ROOT = Path(__file__).resolve().parents[2]
PREVIOUS = "d7a1c9e4b260"
REVISION = "f1b4c8d2a6e9"
TENANT = "t-office"
SEED = (
    "INSERT INTO tenants (id, name) VALUES ('t-office', 'office test')",
    "INSERT INTO users (id, tenant_id, email, password_hash, role, name, is_active) "
    "VALUES ('u-office', 't-office', 'o@x.pl', 'h', 'user', '', true)",
    "INSERT INTO answer (id, tenant_id, user_id, question, kind, confidence, notice) "
    "VALUES ('00000000-0000-0000-0000-000000000001', 't-office', 'u-office', 'q', "
    "'answer', 0.9, 'n')",
    "INSERT INTO citation (answer_id, tenant_id, position, source_url, quote, confidence) "
    "VALUES ('00000000-0000-0000-0000-000000000001', 't-office', 0, "
    "'https://example.gov.pl/', 'quote', 0.9)",
)
ROWS = "SELECT quote FROM citation"
FORCED = "SELECT relforcerowsecurity FROM pg_class WHERE relname = 'citation'"


def _alembic_config() -> Config:
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(REPO_ROOT / "migrations"))
    return cfg


def _sql(db: ScratchDb, sql: str) -> list[tuple[object, ...]]:
    return [tuple(row) for row in tenant_sql(db.owner_url, TENANT, sql)]


@pytest.fixture
def scratch(postgres_url: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[ScratchDb]:
    """Database at the previous revision with one saved answer and citation."""
    with scratch_database("migoffice") as db:
        monkeypatch.setenv("POSTGRES_URL", db.app_url)
        monkeypatch.setenv("POSTGRES_OWNER_URL", db.owner_url)
        command.upgrade(_alembic_config(), PREVIOUS)
        for sql in SEED:
            _sql(db, sql)
        yield db


def test_upgrade_and_downgrade_keep_the_saved_citation(scratch: ScratchDb) -> None:
    command.upgrade(_alembic_config(), REVISION)
    assert _sql(scratch, "SELECT quote, verify_with_office, last_checked FROM citation") == [
        ("quote", None, None)
    ]
    command.downgrade(_alembic_config(), PREVIOUS)
    assert _sql(scratch, ROWS) == [("quote",)]
    assert _sql(scratch, FORCED) == [(True,)]


def test_upgrade_runs_again_after_a_half_done_run(scratch: ScratchDb) -> None:
    command.upgrade(_alembic_config(), REVISION)
    command.stamp(_alembic_config(), PREVIOUS)
    command.upgrade(_alembic_config(), REVISION)
    assert _sql(scratch, ROWS) == [("quote",)]


@pytest.mark.parametrize(
    "assignment",
    [
        "verify_with_office = 'Ask.'",
        "last_checked = DATE '2026-01-02'",
        "verify_with_office = ' ', last_checked = DATE '2026-01-02'",
    ],
)
def test_check_rejects_a_half_or_blank_pair(scratch: ScratchDb, assignment: str) -> None:
    command.upgrade(_alembic_config(), REVISION)
    with pytest.raises(DBAPIError, match="ck_citation_office"):
        _sql(scratch, "UPDATE citation SET " + assignment)  # noqa: S608


def test_downgrade_stops_while_a_note_is_stored(scratch: ScratchDb) -> None:
    command.upgrade(_alembic_config(), REVISION)
    _sql(scratch, "UPDATE citation SET verify_with_office = 'Ask.', last_checked = now()")
    with pytest.raises(RuntimeError, match="1 rows with an office note"):
        command.downgrade(_alembic_config(), PREVIOUS)
    assert _sql(scratch, "SELECT verify_with_office FROM citation") == [("Ask.",)]
    assert _sql(scratch, FORCED) == [(True,)]

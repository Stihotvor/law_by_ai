"""Migration of the ``translations`` columns in a scratch database.

Skipped if PostgreSQL is unreachable.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from factories.scratch_db import ScratchDb, scratch_database
from sqlalchemy import create_engine, text

pytestmark = pytest.mark.integration

REPO_ROOT = Path(__file__).resolve().parents[2]
PREVIOUS = "a4c9e2d7b513"
REVISION = "c3e9a1f7b504"
INSERT_PROCEDURE = (
    "INSERT INTO procedure (slug, title, schema_version, revision) VALUES ('old', 'Old', 2, 1)"
)
INSERT_VERSION_3 = (
    "INSERT INTO procedure_revision (procedure_id, revision, content, actor) "
    "SELECT id, 2, '{\"schema_version\": 3}'::jsonb, 'tester' FROM procedure"
)


def _run(url: str, sql: str) -> list[tuple[Any, ...]]:
    engine = create_engine(url, future=True)
    try:
        with engine.begin() as conn:
            result = conn.execute(text(sql))
            return [tuple(row) for row in result.all()] if result.returns_rows else []
    finally:
        engine.dispose()


def _config() -> Config:
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(REPO_ROOT / "migrations"))
    return cfg


@pytest.fixture
def scratch(postgres_url: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[ScratchDb]:
    """Database at the previous revision with one procedure."""
    with scratch_database("migtrans") as db:
        monkeypatch.setenv("POSTGRES_URL", db.app_url)
        monkeypatch.setenv("POSTGRES_OWNER_URL", db.owner_url)
        command.upgrade(_config(), PREVIOUS)
        _run(db.owner_url, INSERT_PROCEDURE)
        yield db


def test_round_trip_gives_old_rows_an_empty_object(scratch: ScratchDb) -> None:
    command.upgrade(_config(), REVISION)
    assert _run(scratch.owner_url, "SELECT translations FROM procedure") == [({},)]

    command.downgrade(_config(), PREVIOUS)
    command.upgrade(_config(), REVISION)
    assert _run(scratch.owner_url, "SELECT count(*) FROM procedure") == [(1,)]


def test_downgrade_stops_while_a_version_3_revision_exists(scratch: ScratchDb) -> None:
    command.upgrade(_config(), REVISION)
    _run(scratch.owner_url, INSERT_VERSION_3)

    with pytest.raises(RuntimeError, match="schema version 3"):
        command.downgrade(_config(), PREVIOUS)
    assert _run(scratch.owner_url, "SELECT translations FROM procedure") == [({},)]

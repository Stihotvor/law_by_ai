"""Migration of ``procedure.aliases`` and ``procedure_step.text_pl`` in a scratch database.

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
from sqlalchemy.exc import DBAPIError

pytestmark = pytest.mark.integration

REPO_ROOT = Path(__file__).resolve().parents[2]
PREVIOUS = "c9d4b72e15a8"
REVISION = "a4c7e2d95b18"
TABLES = ("procedure", "procedure_step", "procedure_revision")
INSERT_PROCEDURE = (
    "INSERT INTO procedure (slug, title, schema_version, revision) VALUES ('old', 'Old', 1, 1)"
)
INSERT_STEP = (
    "INSERT INTO procedure_step "
    "(procedure_id, position, key, text, source_url, last_checked, verify_with_office) "
    "SELECT id, 0, 'one', 'One.', 'https://example.gov.pl/', DATE '2026-11-01', 'Ask.' "
    "FROM procedure WHERE slug = 'old'"
)
INSERT_REVISION = (
    "INSERT INTO procedure_revision (procedure_id, revision, content, actor) "
    "SELECT id, 1, '{\"slug\": \"old\"}'::jsonb, 'tester' FROM procedure WHERE slug = 'old'"
)
GRANTS = (
    "SELECT table_name, privilege_type FROM information_schema.role_table_grants "
    "WHERE grantee = 'lawbyai_app' AND table_name = ANY(:tables) ORDER BY 1, 2"
)
COUNTS = (
    "SELECT (SELECT count(*) FROM procedure), (SELECT count(*) FROM procedure_step), "
    "(SELECT count(*) FROM procedure_revision)"
)
COLUMNS = (
    "SELECT table_name, column_name FROM information_schema.columns "
    "WHERE column_name IN ('aliases', 'text_pl') ORDER BY 1"
)


def _run(url: str, sql: str, **params: Any) -> list[tuple[Any, ...]]:
    engine = create_engine(url, future=True)
    try:
        with engine.begin() as conn:
            result = conn.execute(text(sql), params)
            return [tuple(row) for row in result.all()] if result.returns_rows else []
    finally:
        engine.dispose()


def _alembic_config() -> Config:
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(REPO_ROOT / "migrations"))
    return cfg


@pytest.fixture
def scratch(postgres_url: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[ScratchDb]:
    """Database at the previous revision with one procedure, step and revision row."""
    with scratch_database("migalias") as db:
        monkeypatch.setenv("POSTGRES_URL", db.app_url)
        monkeypatch.setenv("POSTGRES_OWNER_URL", db.owner_url)
        command.upgrade(_alembic_config(), PREVIOUS)
        for sql in (INSERT_PROCEDURE, INSERT_STEP, INSERT_REVISION):
            _run(db.owner_url, sql)
        yield db


def test_round_trip_keeps_rows_and_grants(scratch: ScratchDb) -> None:
    """Scenario: migration round trip."""
    grants = _run(scratch.owner_url, GRANTS, tables=list(TABLES))
    assert grants

    command.upgrade(_alembic_config(), REVISION)
    assert _run(scratch.app_url, COLUMNS) == [
        ("procedure", "aliases"),
        ("procedure_step", "text_pl"),
    ]
    assert _run(scratch.app_url, "SELECT aliases FROM procedure") == [([],)]
    assert _run(scratch.app_url, "SELECT text_pl FROM procedure_step") == [(None,)]
    assert _run(scratch.app_url, COUNTS) == [(1, 1, 1)]
    assert _run(scratch.owner_url, GRANTS, tables=list(TABLES)) == grants

    command.downgrade(_alembic_config(), PREVIOUS)
    assert _run(scratch.app_url, COLUMNS) == []
    assert _run(scratch.app_url, COUNTS) == [(1, 1, 1)]
    assert _run(scratch.owner_url, GRANTS, tables=list(TABLES)) == grants


@pytest.mark.parametrize(
    "aliases", [["a"], ["PESEL", "numer PESEL"], [f"a{n}" for n in range(50)], []]
)
def test_good_aliases_are_accepted(scratch: ScratchDb, aliases: list[str]) -> None:
    command.upgrade(_alembic_config(), REVISION)
    _run(scratch.app_url, "UPDATE procedure SET aliases = CAST(:a AS text[])", a=aliases)
    assert _run(scratch.app_url, "SELECT aliases FROM procedure") == [(aliases,)]


@pytest.mark.parametrize(
    ("sql", "value", "constraint"),
    [
        ("aliases", [f"a{n}" for n in range(51)], "ck_procedure_aliases_max"),
        ("aliases", [""], "ck_procedure_aliases_not_blank"),
        ("aliases", ["  "], "ck_procedure_aliases_not_blank"),
        ("aliases", ["a", " ", "b"], "ck_procedure_aliases_not_blank"),
        ("aliases", ["a", None], "ck_procedure_aliases_not_blank"),
        ("text_pl", " ", "ck_procedure_step_text_pl"),
    ],
)
def test_checks_reject_bad_values(
    scratch: ScratchDb, sql: str, value: object, constraint: str
) -> None:
    command.upgrade(_alembic_config(), REVISION)
    statement = (
        "UPDATE procedure SET aliases = CAST(:v AS text[])"
        if sql == "aliases"
        else "UPDATE procedure_step SET text_pl = :v"
    )
    with pytest.raises(DBAPIError) as info:
        _run(scratch.app_url, statement, v=value)
    assert constraint in str(info.value)

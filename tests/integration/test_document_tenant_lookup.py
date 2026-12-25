"""Migration of the document lookups: owner, grants, downgrade and repeat."""

from __future__ import annotations

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from factories.scratch_db import scratch_database
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import ProgrammingError

pytestmark = pytest.mark.integration

REPO_ROOT = Path(__file__).resolve().parents[2]
BEFORE, REVISION = "d4c8a1e97f36", "b61e0d7f4a25"
FUNCTIONS_SQL = text(
    "SELECT p.proname, r.rolname, p.prosecdef, p.proconfig, "
    "has_function_privilege('lawbyai_app', p.oid, 'EXECUTE'), "
    "has_function_privilege('public', p.oid, 'EXECUTE') "
    "FROM pg_proc p JOIN pg_roles r ON r.oid = p.proowner "
    "WHERE p.proname IN ('document_ids_after', 'document_tenants') ORDER BY 1"
)
SAFE = ("lawbyai_auth", True, ["search_path=pg_catalog, pg_temp"], True, False)


def _functions(engine: Engine) -> list[tuple[object, ...]]:
    with engine.connect() as conn:
        return [tuple(row) for row in conn.execute(FUNCTIONS_SQL)]


def test_upgrade_downgrade_and_upgrade_again(monkeypatch: pytest.MonkeyPatch) -> None:
    config = Config(str(REPO_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(REPO_ROOT / "migrations"))
    with scratch_database("lookup") as db:
        monkeypatch.setenv("POSTGRES_URL", db.app_url)
        monkeypatch.setenv("POSTGRES_OWNER_URL", db.owner_url)
        engine = create_engine(db.app_url)
        try:
            for _ in range(2):
                command.upgrade(config, REVISION)
                assert _functions(engine) == [
                    ("document_ids_after", *SAFE),
                    ("document_tenants", *SAFE),
                ]
                with engine.begin() as conn:
                    conn.execute(text("UPDATE chunk SET area = 'family'"))
                with pytest.raises(ProgrammingError), engine.begin() as conn:
                    conn.execute(text("UPDATE chunk SET text = 'x'"))
                command.downgrade(config, BEFORE)
                assert _functions(engine) == []
                with pytest.raises(ProgrammingError), engine.begin() as conn:
                    conn.execute(text("UPDATE chunk SET area = 'family'"))
        finally:
            engine.dispose()

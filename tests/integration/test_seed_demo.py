"""scripts/seed_demo.py with the real store on an empty scratch database.

Skipped if PostgreSQL is unreachable.
"""

from __future__ import annotations

import importlib.util
import secrets
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from factories.scratch_db import ScratchDb, scratch_database
from sqlalchemy import create_engine, text

from config.settings import get_settings
from core.security import ADMIN, tenant_context
from core.security.passwords import check_password
from plugins.relational_db.postgres import PostgreSQLStore

pytestmark = pytest.mark.integration

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "scripts" / "seed_demo.py"
ADMIN_EMAIL = "demo-admin@example.com"
TENANT = "demo-tenant"
ADMIN_PW = secrets.token_urlsafe(18)
DEMO_PW = secrets.token_urlsafe(18)
# Read as the owner: row level security would hide a tenant row from the app role.
DOCS_SQL = "SELECT id, status, tenant_id, source_url FROM legal_document ORDER BY id"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("seed_demo", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _rows(url: str, sql: str) -> list[tuple[Any, ...]]:
    engine = create_engine(url, future=True)
    try:
        with engine.connect() as conn:
            return [tuple(row) for row in conn.execute(text(sql)).all()]
    finally:
        engine.dispose()


@pytest.fixture
def stack(postgres_url: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[ScratchDb]:
    """A migrated scratch database with a tenant and an admin, like the init service."""
    with scratch_database("demoseed") as db:
        monkeypatch.setenv("POSTGRES_URL", db.app_url)
        monkeypatch.setenv("POSTGRES_OWNER_URL", db.owner_url)
        monkeypatch.setenv("INIT_ADMIN_EMAIL", ADMIN_EMAIL)
        monkeypatch.setenv("DEMO_SEED", "1")
        monkeypatch.setenv("DEMO_USER_PASSWORD", DEMO_PW)
        get_settings.cache_clear()
        cfg = Config(str(REPO_ROOT / "alembic.ini"))
        cfg.set_main_option("script_location", str(REPO_ROOT / "migrations"))
        store = PostgreSQLStore()
        try:
            command.upgrade(cfg, "head")
            with tenant_context(TENANT):
                store.create_tenant("Demo", tenant_id=TENANT)
                store.create_user(
                    email=ADMIN_EMAIL,
                    password=ADMIN_PW,
                    role=ADMIN,
                    tenant_id=TENANT,
                )
            yield db
        finally:
            store.close()
            get_settings.cache_clear()


def test_seed_twice(stack: ScratchDb, capsys: pytest.CaptureFixture[str]) -> None:
    module = _load()
    assert module.main() == 0
    first_out = capsys.readouterr().out
    assert "demo user created" in first_out
    assert DEMO_PW not in first_out
    first = _rows(stack.owner_url, DOCS_SQL)

    assert len(first) == 8
    assert all(row[2] is None for row in first), "every demo document is shared"
    assert sum(row[1] == "needs_review" for row in first) == 4
    assert sum(row[1] == "approved" for row in first) == 4
    assert all(row[3].startswith("https://example.com/demo/") for row in first)

    store = PostgreSQLStore()
    try:
        with tenant_context(TENANT):
            user = store.get_user_by_email(module.DEMO_EMAIL)
        login = store.get_login_user(module.DEMO_EMAIL)
    finally:
        store.close()
    assert user is not None
    assert user["role"] == "user"
    assert login is not None
    assert check_password(DEMO_PW, login["password_hash"])

    assert module.main() == 0
    second_out = capsys.readouterr().out
    assert "exists; password unchanged" in second_out
    assert DEMO_PW not in second_out
    assert _rows(stack.owner_url, DOCS_SQL) == first


def test_a_rerun_updates_the_links_of_an_older_seed(stack: ScratchDb) -> None:
    """An older seed wrote ``demo://`` links, which no citation accepts."""
    module = _load()
    assert module.main() == 0
    first = _rows(stack.owner_url, DOCS_SQL)
    engine = create_engine(stack.owner_url, future=True)
    try:
        with engine.begin() as conn:
            old = "UPDATE legal_document SET source_url = 'demo://' || id"
            assert conn.execute(text(old)).rowcount == len(first)
    finally:
        engine.dispose()

    assert module.main() == 0
    assert _rows(stack.owner_url, DOCS_SQL) == first


def test_missing_admin_fails_without_writing(
    stack: ScratchDb, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("INIT_ADMIN_EMAIL", "nobody@example.com")
    get_settings.cache_clear()
    assert _load().main() == 1
    assert "no active admin" in capsys.readouterr().err
    assert _rows(stack.owner_url, DOCS_SQL) == []

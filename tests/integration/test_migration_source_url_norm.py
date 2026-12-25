"""Migration a8d3f6b21c09: ``rejected_document.source_url_norm`` (backfill, reversibility).

Marked ``integration``: runs Alembic against a scratch database (``mig182_<hex>``)
created by the test-only superuser and dropped afterwards. The owner migrates and
writes legacy rows at the previous revision; the app role asserts privileges.
"""

from __future__ import annotations

import importlib.util
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType

import pytest
from alembic import command
from alembic.config import Config
from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext
from factories.db_probe import can_connect
from factories.scratch_db import ScratchDb, scratch_database
from sqlalchemy import Engine, create_engine, inspect, text

from config.settings import get_settings

pytestmark = pytest.mark.integration

PREVIOUS_REVISION = "e5a3c91d7b24"
NEW_REVISION = "a8d3f6b21c09"
INDEX = "ix_rejected_document_source_url_norm"
REPO_ROOT = Path(__file__).resolve().parents[2]
LEGACY = [
    ("HTTPS://X.Example/a/#s1", "https://x.example/a"),
    ("https://x/a?utm_source=m&id=3", "https://x/a?id=3"),
    ("not a url", "not a url"),
]
INSERT_LEGACY = text(
    "INSERT INTO rejected_document (document_id, source_url, admin, rejected_at) "
    "VALUES (:doc, :url, 'admin', now())"
)
PRIV_SQL = "SELECT has_table_privilege('lawbyai_app', 'public.rejected_document', :priv)"


def _alembic_config() -> Config:
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(REPO_ROOT / "migrations"))
    return cfg


@pytest.fixture(scope="module")
def scratch() -> Iterator[ScratchDb]:
    """Throwaway database; the env URLs point at it."""
    if not can_connect(get_settings().postgres_url):
        pytest.skip("PostgreSQL unavailable")
    with scratch_database("mig182") as db, pytest.MonkeyPatch.context() as mp:
        mp.setenv("POSTGRES_URL", db.app_url)
        mp.setenv("POSTGRES_OWNER_URL", db.owner_url)
        yield db


@pytest.fixture
def owner(scratch: ScratchDb) -> Iterator[Engine]:
    """Owner engine; the schema is at the previous revision with no rows, then back at head."""
    cfg = _alembic_config()
    command.upgrade(cfg, PREVIOUS_REVISION)
    command.downgrade(cfg, PREVIOUS_REVISION)
    eng = create_engine(scratch.owner_url, future=True)
    with eng.begin() as conn:
        conn.execute(text("DELETE FROM rejected_document"))
    yield eng
    eng.dispose()
    command.upgrade(cfg, "head")


def _columns(engine: Engine) -> set[str]:
    return {c["name"] for c in inspect(engine).get_columns("rejected_document")}


def _index_names(engine: Engine) -> set[str]:
    return {ix["name"] for ix in inspect(engine).get_indexes("rejected_document") if ix["name"]}


def _insert_legacy(engine: Engine) -> None:
    with engine.begin() as conn:
        for i, (url, _) in enumerate(LEGACY):
            conn.execute(INSERT_LEGACY, {"doc": f"d{i}", "url": url})


def _raw(engine: Engine) -> list[str]:
    with engine.connect() as conn:
        rows = conn.execute(text("SELECT source_url FROM rejected_document ORDER BY id"))
        return [r[0] for r in rows]


def _norm(engine: Engine) -> list[str | None]:
    with engine.connect() as conn:
        rows = conn.execute(text("SELECT source_url_norm FROM rejected_document ORDER BY id"))
        return [r[0] for r in rows]


def test_legacy_rows_are_backfilled(owner: Engine) -> None:
    command.downgrade(_alembic_config(), PREVIOUS_REVISION)
    _insert_legacy(owner)

    command.upgrade(_alembic_config(), NEW_REVISION)

    assert _norm(owner) == [norm for _, norm in LEGACY]
    assert _raw(owner) == [url for url, _ in LEGACY]
    assert INDEX in _index_names(owner)
    assert "ix_rejected_document_source_url" in _index_names(owner)


def test_column_is_not_null_and_no_null_after_backfill(owner: Engine) -> None:
    command.downgrade(_alembic_config(), PREVIOUS_REVISION)
    _insert_legacy(owner)

    command.upgrade(_alembic_config(), NEW_REVISION)

    column = next(
        c for c in inspect(owner).get_columns("rejected_document") if c["name"] == "source_url_norm"
    )
    assert column["nullable"] is False
    with owner.connect() as conn:
        nulls = conn.execute(
            text("SELECT count(*) FROM rejected_document WHERE source_url_norm IS NULL")
        ).scalar_one()
    assert nulls == 0
    assert len(_norm(owner)) == len(LEGACY)


def test_downgrade_keeps_the_raw_value(owner: Engine) -> None:
    cfg = _alembic_config()
    command.downgrade(cfg, PREVIOUS_REVISION)
    _insert_legacy(owner)
    command.upgrade(cfg, NEW_REVISION)

    command.downgrade(cfg, PREVIOUS_REVISION)

    assert "source_url_norm" not in _columns(owner)
    assert INDEX not in _index_names(owner)
    assert _raw(owner) == [url for url, _ in LEGACY]


def test_upgrade_downgrade_upgrade_with_rows(owner: Engine) -> None:
    cfg = _alembic_config()
    command.downgrade(cfg, PREVIOUS_REVISION)
    _insert_legacy(owner)

    command.upgrade(cfg, NEW_REVISION)
    command.downgrade(cfg, PREVIOUS_REVISION)
    command.upgrade(cfg, NEW_REVISION)

    norms = _norm(owner)
    assert None not in norms
    assert norms == [norm for _, norm in LEGACY]


def test_non_owner_role_fails_early(owner: Engine, scratch: ScratchDb) -> None:
    command.downgrade(_alembic_config(), PREVIOUS_REVISION)
    app = create_engine(scratch.app_url, future=True)
    try:
        with app.connect() as conn:
            ctx = MigrationContext.configure(conn)
            with Operations.context(ctx), pytest.raises(RuntimeError, match="lawbyai_owner"):
                _revision_module().upgrade()
    finally:
        app.dispose()

    assert "source_url_norm" not in _columns(owner)


def _revision_module() -> ModuleType:
    path = next((REPO_ROOT / "migrations" / "versions").glob(f"{NEW_REVISION}_*.py"))
    spec = importlib.util.spec_from_file_location("rev_source_url_norm_it", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("priv", ["UPDATE", "DELETE", "TRUNCATE"])
def test_app_role_stays_append_only(owner: Engine, scratch: ScratchDb, priv: str) -> None:
    command.upgrade(_alembic_config(), NEW_REVISION)
    app = create_engine(scratch.app_url, future=True)
    try:
        with app.connect() as conn:
            assert conn.execute(text(PRIV_SQL), {"priv": priv}).scalar_one() is False
    finally:
        app.dispose()

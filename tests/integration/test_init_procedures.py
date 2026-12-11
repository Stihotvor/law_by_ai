"""Init program against a scratch PostgreSQL: the procedures seed is idempotent.

Marked ``integration``. Runs on an empty scratch database so no rows are left in
the shared test database. Skipped if PostgreSQL is unreachable.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from factories.bootstrap import FakeBucket, FakeSettings
from factories.scratch_db import ScratchDb, scratch_database
from sqlalchemy import create_engine, text

from bootstrap.init_stack import run
from config.settings import get_settings
from plugins.relational_db.postgres import PostgreSQLStore

pytestmark = pytest.mark.integration


@pytest.fixture
def scratch(postgres_url: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[ScratchDb]:
    """An empty scratch database; the settings point at it."""
    with scratch_database("initproc") as db:
        monkeypatch.setenv("POSTGRES_URL", db.app_url)
        monkeypatch.setenv("POSTGRES_OWNER_URL", db.owner_url)
        monkeypatch.setenv("BCRYPT_ROUNDS", "4")
        get_settings.cache_clear()
        try:
            yield db
        finally:
            get_settings.cache_clear()


def _count(url: str, table: str) -> int:
    """Return the row count of a shared procedure table."""
    engine = create_engine(url, future=True)
    try:
        with engine.connect() as conn:
            return int(conn.execute(text(f"SELECT count(*) FROM {table}")).scalar_one())  # noqa: S608
    finally:
        engine.dispose()


def test_qa_014_first_revisions_are_system_seed_via_app_role(scratch: ScratchDb) -> None:
    """Check that init writes revisions as system:seed and the app role holds no owner rights."""
    settings = FakeSettings(postgres_url=scratch.app_url, postgres_owner_url=scratch.owner_url)
    store = PostgreSQLStore()
    try:
        assert run(settings, store, FakeBucket()) == 0
    finally:
        store.close()
    engine = create_engine(scratch.app_url, future=True)
    try:
        with engine.connect() as conn:
            actors = conn.execute(text("SELECT actor FROM procedure_revision")).scalars().all()
            user = conn.execute(text("SELECT current_user")).scalar_one()
            owns = conn.execute(
                text("SELECT tableowner FROM pg_tables WHERE tablename = 'procedure'")
            ).scalar_one()
    finally:
        engine.dispose()
    assert actors == ["system:seed"] * 3
    assert user != owns


def test_run_twice_keeps_three_procedures_and_revisions(scratch: ScratchDb) -> None:
    """Check that two init runs leave 3 procedures and 3 revisions."""
    settings = FakeSettings(postgres_url=scratch.app_url, postgres_owner_url=scratch.owner_url)
    for _ in range(2):
        store = PostgreSQLStore()
        try:
            assert run(settings, store, FakeBucket()) == 0
        finally:
            store.close()
        assert _count(scratch.app_url, "procedure") == 3
        assert _count(scratch.app_url, "procedure_revision") == 3

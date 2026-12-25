"""Migration b3e9d5a17c62: the source URL indexes take a URL of any allowed length.

Marked ``integration``: runs Alembic against a scratch database.
"""

from __future__ import annotations

import random
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from factories.scratch_db import scratch_database
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import IntegrityError, OperationalError

from data.models import Base, LegalDocument, RejectedDocument
from plugins.relational_db.postgres import SOURCE_URL_INDEX

pytestmark = pytest.mark.integration

PREVIOUS_REVISION = "a9c3e7d15f62"
NEW_REVISION = "b3e9d5a17c62"
URL_COLUMNS = ("source_url", "source_url_norm")
REPO_ROOT = Path(__file__).resolve().parents[2]
_letters = random.Random(1)  # noqa: S311
# 1024 characters, about 3000 bytes that PostgreSQL cannot compress.
LONG_URL = "https://x.pl/" + "".join(chr(_letters.randint(0x4E00, 0x9FFF)) for _ in range(1011))
SHORT_URL = "https://x.pl/a"
INSERT_DOCUMENT = text(
    "INSERT INTO legal_document (id, title, content, source, source_url, source_url_norm, "
    "last_updated, is_processed, tenant_id) "
    "VALUES (gen_random_uuid()::text, 't', 'c', 's', :url, :url, now(), false, :tenant)"
)
INSERT_REJECTED = text(
    "INSERT INTO rejected_document (document_id, source_url, source_url_norm, admin, rejected_at) "
    "VALUES ('gone', :url, :norm, 'admin@example.com', now())"
)
INDEXES = text(
    "SELECT indexname, indexdef FROM pg_indexes "
    "WHERE tablename IN ('legal_document', 'rejected_document')"
)


@pytest.fixture
def migrated() -> Iterator[tuple[Engine, Config]]:
    """Owner engine and Alembic config of a scratch database at the previous revision."""
    with scratch_database("migurl") as db:
        cfg = Config(str(REPO_ROOT / "alembic.ini"))
        cfg.set_main_option("script_location", str(REPO_ROOT / "migrations"))
        cfg.set_main_option("sqlalchemy.url", db.owner_url.replace("%", "%%"))
        command.upgrade(cfg, PREVIOUS_REVISION)
        engine = create_engine(db.owner_url, future=True)
        try:
            yield engine, cfg
        finally:
            engine.dispose()


def _indexes(engine: Engine) -> dict[str, str]:
    with engine.connect() as conn:
        return {row.indexname: row.indexdef for row in conn.execute(INDEXES)}


def _add_document(engine: Engine, url: str, tenant: str | None = None) -> None:
    with engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.current_tenant', :t, true)"), {"t": tenant or ""})
        conn.execute(INSERT_DOCUMENT, {"url": url, "tenant": tenant})


def _add_rejected(engine: Engine, url: str, norm: str) -> None:
    with engine.begin() as conn:
        conn.execute(INSERT_REJECTED, {"url": url, "norm": norm})


def test_long_url_fits_only_after_the_upgrade(migrated: tuple[Engine, Config]) -> None:
    engine, cfg = migrated
    rejected = ((LONG_URL, SHORT_URL), (SHORT_URL, LONG_URL))
    with pytest.raises(OperationalError, match=SOURCE_URL_INDEX):
        _add_document(engine, LONG_URL)
    for (url, norm), column in zip(rejected, URL_COLUMNS, strict=True):
        with pytest.raises(OperationalError, match=f'"ix_rejected_document_{column}"'):
            _add_rejected(engine, url, norm)

    command.upgrade(cfg, NEW_REVISION)

    _add_document(engine, LONG_URL)
    for url, norm in rejected:
        _add_rejected(engine, url, norm)


@pytest.mark.parametrize("url", [SHORT_URL, LONG_URL])
def test_one_row_per_tenant_and_url_after_the_upgrade(
    migrated: tuple[Engine, Config], url: str
) -> None:
    engine, cfg = migrated
    command.upgrade(cfg, NEW_REVISION)

    for tenant in (None, "a", "b"):
        _add_document(engine, url, tenant)
        with pytest.raises(IntegrityError, match=SOURCE_URL_INDEX):
            _add_document(engine, url, tenant)
    for _ in range(2):
        _add_document(engine, "")  # an empty URL names no document


def test_existing_rows_keep_the_unique_rule(migrated: tuple[Engine, Config]) -> None:
    engine, cfg = migrated
    _add_document(engine, SHORT_URL)

    command.upgrade(cfg, NEW_REVISION)

    with pytest.raises(IntegrityError, match=SOURCE_URL_INDEX):
        _add_document(engine, SHORT_URL)


def test_downgrade_restores_the_indexes(migrated: tuple[Engine, Config]) -> None:
    engine, cfg = migrated
    before = _indexes(engine)
    command.upgrade(cfg, NEW_REVISION)
    after = _indexes(engine)
    assert after != before
    _add_document(engine, SHORT_URL)

    command.downgrade(cfg, PREVIOUS_REVISION)
    assert _indexes(engine) == before

    command.upgrade(cfg, NEW_REVISION)
    assert _indexes(engine) == after


def test_the_models_build_the_same_indexes(migrated: tuple[Engine, Config]) -> None:
    engine, cfg = migrated
    command.upgrade(cfg, NEW_REVISION)
    after = _indexes(engine)
    names = {SOURCE_URL_INDEX, *(f"ix_rejected_document_{c}" for c in URL_COLUMNS)}
    models = [
        index
        for model in (LegalDocument, RejectedDocument)
        for index in Base.metadata.tables[model.__tablename__].indexes
        if index.name in names
    ]
    assert len(models) == len(names)

    with engine.begin() as conn:
        for index in models:
            index.drop(conn)
            index.create(conn)

    assert _indexes(engine) == after


def test_downgrade_with_a_long_url_changes_nothing(migrated: tuple[Engine, Config]) -> None:
    engine, cfg = migrated
    command.upgrade(cfg, NEW_REVISION)
    after = _indexes(engine)
    _add_document(engine, LONG_URL)

    with pytest.raises(OperationalError, match=SOURCE_URL_INDEX):
        command.downgrade(cfg, PREVIOUS_REVISION)

    assert _indexes(engine) == after
    with engine.connect() as conn:
        version = conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
        assert version == NEW_REVISION
        assert conn.execute(text("SELECT count(*) FROM legal_document")).scalar_one() == 1

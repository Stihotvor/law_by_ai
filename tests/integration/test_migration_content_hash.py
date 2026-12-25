"""Migration e10a5c7d9f31: ``legal_document.content_hash`` is filled for existing rows.

Marked ``integration``: runs Alembic against a scratch database (``mig101_<hex>``).
"""

from __future__ import annotations

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from factories.scratch_db import scratch_database
from sqlalchemy import create_engine, inspect, text

from core.content_hash import content_hash

pytestmark = pytest.mark.integration

PREVIOUS_REVISION = "d3f18a7c4b20"
NEW_REVISION = "e10a5c7d9f31"
REPO_ROOT = Path(__file__).resolve().parents[2]
TEXTS = {"d1": "Art. 1.\n Treść", "d2": ""}


def test_upgrade_fills_the_hash_and_downgrade_keeps_the_rows() -> None:
    with scratch_database("mig101") as db:
        cfg = Config(str(REPO_ROOT / "alembic.ini"))
        cfg.set_main_option("script_location", str(REPO_ROOT / "migrations"))
        cfg.set_main_option("sqlalchemy.url", db.owner_url.replace("%", "%%"))
        command.upgrade(cfg, PREVIOUS_REVISION)
        engine = create_engine(db.owner_url, future=True)
        try:
            with engine.begin() as conn:
                conn.execute(
                    text(
                        "INSERT INTO legal_document (id, title, content, source, source_url, "
                        "source_url_norm, last_updated, is_processed) "
                        "VALUES (:id, 't', :content, 's', :url, :url, now(), false)"
                    ),
                    [{"id": k, "content": v, "url": f"u-{k}"} for k, v in TEXTS.items()],
                )
            for _ in range(2):
                command.upgrade(cfg, NEW_REVISION)
                with engine.connect() as conn:
                    rows = conn.execute(text("SELECT id, content_hash FROM legal_document"))
                    assert dict(rows.tuples().all()) == {
                        k: content_hash(v) for k, v in TEXTS.items()
                    }
                command.downgrade(cfg, PREVIOUS_REVISION)
            columns = {c["name"] for c in inspect(engine).get_columns("legal_document")}
            assert "content_hash" not in columns
            with engine.connect() as conn:
                rows = conn.execute(text("SELECT id, content FROM legal_document"))
                assert dict(rows.tuples().all()) == TEXTS
        finally:
            engine.dispose()

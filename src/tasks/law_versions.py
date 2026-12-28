"""Celery task that brings the article versions of the tracked laws up to date."""

from __future__ import annotations

import logging
from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import create_engine

from agents.law_versions import SejmActSource
from config.settings import get_settings
from core.law_versions.update import build_law
from plugins.relational_db.law_versions import PostgresLawVersionStore
from tasks.celery_app import UPDATE_LAW_VERSIONS, app

_log = logging.getLogger(__name__)

__all__ = ["update_law_versions"]


@app.task(name=UPDATE_LAW_VERSIONS)
def update_law_versions() -> dict[str, int]:
    """Build and save every law of ``LAW_VERSIONS``; one that fails does not stop the rest."""
    settings = get_settings()
    counts = {"saved": 0, "unchanged": 0, "failed": 0}
    if not settings.law_versions:
        return counts
    today = datetime.now(ZoneInfo("Europe/Warsaw")).date()
    engine = create_engine(settings.postgres_url, future=True, pool_size=1, max_overflow=0)
    source = SejmActSource()
    try:
        store = PostgresLawVersionStore(engine)
        for law, first in settings.law_versions:
            try:
                built = build_law(source, law, first, today)
                added = store.save(law, built.versions, built.known_until, may_retract=True)
            except Exception as error:  # one law must not stop the others
                counts["failed"] += 1
                _log.error("law update failed: law=%s error=%s", law, type(error).__name__)
                continue
            counts["saved" if added else "unchanged"] += 1
            _log.info(
                "law updated: law=%s versions=%d known_until=%s saved=%s",
                law,
                len(built.versions),
                built.known_until,
                added,
            )
    finally:
        source.close()
        engine.dispose()
    return counts

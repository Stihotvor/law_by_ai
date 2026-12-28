"""Celery task that brings the article versions of the tracked laws up to date."""

from __future__ import annotations

import logging
from datetime import date, datetime
from zoneinfo import ZoneInfo

from sqlalchemy import create_engine

from agents.law_versions import SejmActSource
from agents.law_versions.index import index_wordings
from config.settings import get_settings
from core.embeddings import EmbeddingClient
from core.law_versions.build import ArticleVersion
from core.law_versions.update import build_law
from plugins.relational_db.law_versions import PostgresLawVersionStore
from storage.qdrant_law import QdrantLawStore
from tasks.celery_app import UPDATE_LAW_VERSIONS, app

_log = logging.getLogger(__name__)

__all__ = ["update_law_versions"]


def _update(
    store: PostgresLawVersionStore,
    source: SejmActSource,
    law: str,
    first: str,
    today: date,
    counts: dict[str, int],
) -> None:
    try:
        built = build_law(source, law, first, today)
        added = store.save(law, built.versions, built.known_until, may_retract=True)
    except Exception as error:  # one law must not stop the others
        counts["failed"] += 1
        _log.error("law update failed: law=%s error=%s", law, type(error).__name__)
        return
    counts["saved" if added else "unchanged"] += 1
    _log.info(
        "law updated: law=%s versions=%d known_until=%s saved=%s",
        law,
        len(built.versions),
        built.known_until,
        added,
    )


def _index(law: str, versions: list[ArticleVersion]) -> None:
    if not versions:
        return
    with EmbeddingClient() as embedder, QdrantLawStore() as vectors:
        vectors.ensure_collection()
        count = index_wordings(law, versions, embedder, vectors)
    _log.info("law indexed: law=%s new_wordings=%d", law, count)


@app.task(name=UPDATE_LAW_VERSIONS)
def update_law_versions() -> dict[str, int]:
    """Build, save and index every law of ``LAW_VERSIONS``; one failure does not stop the rest.

    ``unindexed`` counts the laws whose stored build got no vectors; the next run tries again.
    """
    settings = get_settings()
    counts = {"saved": 0, "unchanged": 0, "failed": 0, "unindexed": 0}
    if not settings.law_versions:
        return counts
    today = datetime.now(ZoneInfo("Europe/Warsaw")).date()
    engine = create_engine(settings.postgres_url, future=True, pool_size=1, max_overflow=0)
    source = SejmActSource()
    try:
        store = PostgresLawVersionStore(engine)
        for law, first in settings.law_versions:
            _update(store, source, law, first, today, counts)
            # From the stored build, so that vectors recover when a new build fails.
            try:
                _index(law, store.newest(law))
            except Exception as error:  # search catches up with the next run
                counts["unindexed"] += 1
                _log.error("law index failed: law=%s error=%s", law, type(error).__name__)
    finally:
        source.close()
        engine.dispose()
    return counts

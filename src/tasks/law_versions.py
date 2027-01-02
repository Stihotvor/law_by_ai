"""Celery task that brings the article versions of the tracked laws up to date."""

from __future__ import annotations

import logging
from contextlib import closing
from datetime import date, datetime
from zoneinfo import ZoneInfo

import urllib3
from minio import Minio
from sqlalchemy import Engine, create_engine

from agents.law_versions import SejmActSource
from agents.law_versions.index import index_wordings
from config.settings import get_settings
from core.embeddings import EmbeddingClient
from core.law_versions.build import ArticleVersion
from core.law_versions.update import build_law
from plugins.relational_db.law_versions import PostgresLawVersionStore
from plugins.relational_db.source_files import PostgresSourceIndex
from storage.advisory_lock import AdvisoryLockTimeout, advisory_lock
from storage.qdrant_law import QdrantLawStore
from storage.source_archive import SourceArchive
from tasks.celery_app import UPDATE_LAW_VERSIONS, app

_log = logging.getLogger(__name__)

__all__ = ["update_law_versions"]

# One update at a time, from beat or from the button on Home. Not the graph or migration key.
UPDATE_LOCK_KEY = 0x6C61775F757064  # "law_upd"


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


def _archive(engine: Engine) -> SourceArchive:
    settings = get_settings()
    http = urllib3.PoolManager(
        timeout=urllib3.Timeout(settings.fetch_http_timeout), retries=urllib3.Retry(total=2)
    )
    client = Minio(
        settings.minio_endpoint,
        access_key=settings.minio_access_key,
        secret_key=settings.minio_secret_key,
        secure=settings.minio_secure,
        http_client=http,
    )
    return SourceArchive(PostgresSourceIndex(engine), client, settings.minio_bucket)


def _index(law: str, versions: list[ArticleVersion]) -> None:
    if not versions:
        return
    with EmbeddingClient() as embedder, QdrantLawStore() as vectors:
        vectors.ensure_collection()
        count = index_wordings(law, versions, embedder, vectors)
    _log.info("law indexed: law=%s new_wordings=%d", law, count)


@app.task(name=UPDATE_LAW_VERSIONS, track_started=True)
def update_law_versions() -> dict[str, int]:
    """Build, save and index every law of ``LAW_VERSIONS``; one failure does not stop the rest.

    ``unindexed`` counts the laws whose stored build got no vectors; the next run tries again.
    ``busy`` is 1 when another run holds the lock: this run then changes nothing.
    """
    settings = get_settings()
    counts = {"saved": 0, "unchanged": 0, "failed": 0, "unindexed": 0, "busy": 0}
    if not settings.law_versions:
        return counts
    # Two connections: one holds the lock for the whole run, one serves the store.
    engine = create_engine(settings.postgres_url, future=True, pool_size=2, max_overflow=0)
    try:
        with engine.connect() as connection, advisory_lock(connection, UPDATE_LOCK_KEY, 0):
            _update_all(engine, settings.law_versions, counts)
    except AdvisoryLockTimeout:
        _log.info("law update skipped: another run is active")
        counts["busy"] = 1
    finally:
        engine.dispose()
    return counts


def _update_all(engine: Engine, laws: list[tuple[str, str]], counts: dict[str, int]) -> None:
    today = datetime.now(ZoneInfo("Europe/Warsaw")).date()
    store = PostgresLawVersionStore(engine)
    archive = _archive(engine)
    for law, first in laws:
        # One source a law: it keeps every act it read, too much for all laws together.
        with closing(SejmActSource(archive=archive)) as source:
            _update(store, source, law, first, today, counts)
        # From the stored build, so that vectors recover when a new build fails.
        try:
            _index(law, store.newest(law))
        except Exception as error:  # search catches up with the next run
            counts["unindexed"] += 1
            _log.error("law index failed: law=%s error=%s", law, type(error).__name__)

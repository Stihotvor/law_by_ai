"""Celery task: delete answers older than the retention period.

One call of ``PostgresAnswerStore.purge_expired`` is one transaction and deletes at
most ``BATCH`` answers of all tenants. The task makes one call per run; the next
daily run deletes the rest.

The log holds counts only, never answer text.
"""

from __future__ import annotations

import logging

from sqlalchemy import Engine, create_engine

from config.settings import get_settings
from plugins.relational_db.answers import PostgresAnswerStore
from tasks.celery_app import PURGE_EXPIRED_ANSWERS, app

_log = logging.getLogger(__name__)

__all__ = ["BATCH", "purge_expired_answers"]

BATCH = 10000


def _make_engine() -> Engine:
    """Build a small engine for one run (the purge is one call at a time)."""
    return create_engine(get_settings().postgres_url, future=True, pool_size=1, max_overflow=0)


@app.task(name=PURGE_EXPIRED_ANSWERS)
def purge_expired_answers() -> int:
    """Delete up to ``BATCH`` answers older than ``ANSWER_RETENTION_DAYS``; return the count."""
    days = get_settings().answer_retention_days
    engine = _make_engine()
    try:
        deleted = PostgresAnswerStore(engine).purge_expired(days, batch=BATCH)
    finally:
        engine.dispose()
    _log.info("answer purge done: deleted=%d retention_days=%d", deleted, days)
    return deleted

"""Celery task: delete answers older than the retention period, in batches.

One call of ``PostgresAnswerStore.purge_expired`` is one transaction and deletes at
most ``BATCH`` answers of all tenants. The task repeats the call until one call
deletes fewer rows than ``BATCH``. A hard cap of ``MAX_CALLS`` calls ends the loop;
the task then logs a warning and the next daily run deletes the rest.

The log holds counts only, never answer text.
"""

from __future__ import annotations

import logging
from typing import Protocol

from sqlalchemy import Engine, create_engine

from config.settings import get_settings
from plugins.relational_db.answers import PostgresAnswerStore
from tasks.celery_app import PURGE_EXPIRED_ANSWERS, app

__all__ = ["BATCH", "MAX_CALLS", "purge_expired_answers", "run_purge"]

BATCH = 1000
MAX_CALLS = 1000
_log = logging.getLogger(__name__)


class _Purger(Protocol):
    def purge_expired(self, retention_days: int, batch: int) -> int: ...


def run_purge(store: _Purger, retention_days: int, batch: int, max_calls: int) -> int:
    """Call ``purge_expired`` until a short batch or *max_calls*; return the rows deleted."""
    total = 0
    for _ in range(max_calls):
        deleted = store.purge_expired(retention_days, batch)
        total += deleted
        if deleted < batch:
            return total
    _log.warning(
        "answer purge stopped at the call cap: calls=%d deleted=%d; the next run continues",
        max_calls,
        total,
    )
    return total


def _make_engine() -> Engine:
    """Build a small engine for one run (the purge is one call at a time)."""
    return create_engine(get_settings().postgres_url, future=True, pool_size=1, max_overflow=0)


@app.task(name=PURGE_EXPIRED_ANSWERS)
def purge_expired_answers() -> dict[str, int]:
    """Delete answers older than ``ANSWER_RETENTION_DAYS``; return the total deleted."""
    days = get_settings().answer_retention_days
    engine = _make_engine()
    try:
        total = run_purge(PostgresAnswerStore(engine), days, BATCH, MAX_CALLS)
    finally:
        engine.dispose()
    _log.info("answer purge done: deleted=%d retention_days=%d", total, days)
    return {"deleted": total}

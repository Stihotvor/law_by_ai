"""Celery tasks: delete answers, checklist progress and failed tasks after their retention.

One call of ``purge_expired`` is one transaction and deletes at most ``BATCH`` rows of
all tenants. Each task makes one call per run; the next daily run deletes the rest.

The log holds counts only, never answer text.
"""

from __future__ import annotations

import logging

from sqlalchemy import Engine, create_engine

from config.settings import get_settings
from plugins.relational_db.answers import PostgresAnswerStore
from plugins.relational_db.failed_tasks import PostgresFailedTaskStore
from plugins.relational_db.progress import PostgresProgressStore
from tasks.celery_app import (
    PURGE_EXPIRED_ANSWERS,
    PURGE_EXPIRED_FAILED_TASKS,
    PURGE_EXPIRED_PROGRESS,
    app,
)

_log = logging.getLogger(__name__)

__all__ = [
    "BATCH",
    "purge_expired_answers",
    "purge_expired_failed_tasks",
    "purge_expired_progress",
]

BATCH = 10000  # the purge functions accept at most 10000 rows per call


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


@app.task(name=PURGE_EXPIRED_PROGRESS)
def purge_expired_progress() -> int:
    """Delete up to ``BATCH`` ticks of checklists idle for ``ANSWER_RETENTION_DAYS`` days.

    Checklist progress has the same retention period as the stored answers.
    """
    days = get_settings().answer_retention_days
    engine = _make_engine()
    try:
        deleted = PostgresProgressStore(engine).purge_expired(days, batch=BATCH)
    finally:
        engine.dispose()
    _log.info("progress purge done: deleted=%d retention_days=%d", deleted, days)
    return deleted


@app.task(name=PURGE_EXPIRED_FAILED_TASKS)
def purge_expired_failed_tasks() -> int:
    """Delete up to ``BATCH`` failed-task rows older than the retention; return the count."""
    days = get_settings().failed_task_retention_days
    engine = _make_engine()
    try:
        deleted = PostgresFailedTaskStore(engine).purge_expired(days, batch=BATCH)
    finally:
        engine.dispose()
    _log.info("failed task purge done: deleted=%d retention_days=%d", deleted, days)
    return deleted

"""Celery task: titles and official files of the linked acts that are not loaded.

``fetch_act_titles`` asks the Sejm ELI API for the metadata of a few acts each run, so
that the related laws on Documents have names. A missing act is stored with no title and
tried again later. Any other failure stops the run and stores nothing, so that an outage
blanks no title.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable

from sqlalchemy import Engine, create_engine

from agents.fetch.document_fetcher import DocumentFetcherAgent
from agents.fetch.errors import (
    DocumentNotFoundError,
    FetchError,
    InvalidReferenceError,
    PayloadError,
    ResponseTooLargeError,
)
from config.settings import get_settings
from core.document_links import ActTitle
from plugins.relational_db.act_titles import PostgresActTitleStore
from plugins.relational_db.postgres import apply_tenant_rls
from storage.advisory_lock import AdvisoryLockTimeout, advisory_lock
from tasks.celery_app import FETCH_ACT_TITLES, app

_log = logging.getLogger(__name__)

__all__ = ["fetch_act_titles"]

# One run at a time. Must differ from the other advisory lock keys.
TITLES_LOCK_KEY = 0x6163745F74746C  # "act_ttl"
# Acts of one run, and its longest time: the worker has other tasks to run.
BATCH = 25
RUN_SECONDS = 60
_SOURCE = "sejm_eli"
# The act is missing or its record cannot be used: asking again now gives the same.
_NO_SUCH_ACT = (DocumentNotFoundError, InvalidReferenceError, PayloadError, ResponseTooLargeError)


def _make_engine() -> Engine:
    """A small engine for one run: one connection holds the lock, one works."""
    engine = create_engine(get_settings().postgres_url, future=True, pool_size=2, max_overflow=0)
    apply_tenant_rls(engine)
    return engine


def _look_up(fetcher: DocumentFetcherAgent, law_key: str) -> ActTitle:
    try:
        meta = fetcher.get_document_meta(_SOURCE, fetcher.make_ref(_SOURCE, law_key))
    except _NO_SUCH_ACT as exc:
        _log.warning("act title not found: act=%s %s", law_key, type(exc).__name__)
        return ActTitle(law_key, None)
    return ActTitle(
        law_key,
        meta.title or None,
        meta.extra.get("text_html") is True,
        meta.extra.get("text_pdf") is True,
    )


def _fill(engine: Engine, clock: Callable[[], float] = time.monotonic) -> int:
    """Look up the next acts until the batch or the time is over; return the count saved."""
    store = PostgresActTitleStore(engine)
    end, saved = clock() + RUN_SECONDS, 0
    keys = store.missing(BATCH)
    if not keys:
        return saved
    with DocumentFetcherAgent() as fetcher:
        for law_key in keys:
            if clock() >= end:
                break
            try:
                act = _look_up(fetcher, law_key)
            except FetchError as exc:
                _log.warning("act titles stopped: %s", type(exc).__name__)
                break
            store.save(act)
            saved += 1
    return saved


@app.task(name=FETCH_ACT_TITLES)
def fetch_act_titles() -> int:
    """Store the titles of some linked acts; return how many were saved."""
    engine = _make_engine()
    try:
        with engine.connect() as connection, advisory_lock(connection, TITLES_LOCK_KEY, 0):
            saved = _fill(engine)
    except AdvisoryLockTimeout:
        _log.info("act titles skipped: another run is active")
        return 0
    finally:
        engine.dispose()
    if saved:
        _log.info("act titles saved: %d", saved)
    return saved

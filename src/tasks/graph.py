"""Celery tasks: keep the graph in line with PostgreSQL (ADR-0019).

``sync_graph`` runs each minute. It works through the queue that a trigger on
``legal_document`` fills, so it handles an approve, an edit, a reject and a delete in the
same way. ``rebuild_graph`` queues every law again.

A failure keeps its queue row, with the error name, and the next run tries it again. When
Memgraph is down, the run stops at the first failure and the task fails, so the error is
in the worker log each minute until the service is back.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable

from sqlalchemy import Engine, create_engine

from agents.knowledge_graph.sync import GraphSync
from config.settings import get_settings
from plugins.relational_db.document_links import PostgresDocumentLinkStore
from plugins.relational_db.graph_sync import PostgresGraphSyncQueue
from plugins.relational_db.postgres import apply_tenant_rls
from storage.advisory_lock import AdvisoryLockTimeout, advisory_lock
from storage.memgraph import GraphStoreError, MemgraphStore
from tasks.celery_app import REBUILD_GRAPH, SYNC_GRAPH, app

_log = logging.getLogger(__name__)

__all__ = ["rebuild_graph", "sync_graph"]

# One writer at a time. Must differ from MIGRATION_LOCK_KEY (migrations/env.py).
GRAPH_LOCK_KEY = 0x6C61775F677268  # "law_grh"
# Longest run: beat starts the next one each minute, and other tasks need the worker.
RUN_SECONDS = 50
# Deadline of one graph transaction. A law that thousands of laws cite writes many edges.
GRAPH_TIMEOUT_S = 120.0


def _make_engine() -> Engine:
    """A small engine for one run: one connection holds the lock, one works."""
    engine = create_engine(get_settings().postgres_url, future=True, pool_size=2, max_overflow=0)
    apply_tenant_rls(engine)
    return engine


def _drain(engine: Engine, clock: Callable[[], float] = time.monotonic) -> dict[str, int]:
    """Sync queued documents until the queue is empty or the time is over."""
    queue = PostgresGraphSyncQueue(engine)
    counts = {"synced": 0, "failed": 0}
    run_start, end = queue.now(), clock() + RUN_SECONDS
    item = queue.next(run_start)
    if item is None:
        return counts
    with MemgraphStore(get_settings(), timeout=GRAPH_TIMEOUT_S) as graph:
        sync = GraphSync(PostgresDocumentLinkStore(engine), graph)
        ready = False
        while item is not None and clock() < end:
            try:
                if not ready:
                    graph.ensure_schema()
                    ready = True
                sync.sync(item.document_id)
            except GraphStoreError as exc:
                queue.failed(item, type(exc).__name__)
                _log.error("graph sync stopped: %s, %d documents wait", exc, queue.pending())
                raise
            except Exception as exc:
                # One bad document must not block the others. The message can hold its text.
                queue.failed(item, type(exc).__name__)
                counts["failed"] += 1
                _log.error(
                    "graph sync failed: document=%s %s", item.document_id, type(exc).__name__
                )
            else:
                queue.done(item)
                counts["synced"] += 1
            item = queue.next(run_start)
    return counts


@app.task(name=SYNC_GRAPH)
def sync_graph() -> dict[str, int]:
    """Bring the graph up to date with the queued documents; return the counts."""
    engine = _make_engine()
    try:
        with engine.connect() as connection, advisory_lock(connection, GRAPH_LOCK_KEY, 0):
            counts = _drain(engine)
    except AdvisoryLockTimeout:
        _log.info("graph sync skipped: another run is active")
        return {"synced": 0, "failed": 0}
    finally:
        engine.dispose()
    if any(counts.values()):
        _log.info("graph sync done: synced=%(synced)d failed=%(failed)d", counts)
    return counts


@app.task(name=REBUILD_GRAPH)
def rebuild_graph() -> int:
    """Queue every law, and every document that only the graph still has; return the count.

    ``sync_graph`` then does the work. Safe to run twice and on an empty graph.
    """
    engine = _make_engine()
    try:
        ids = set(PostgresDocumentLinkStore(engine).current_law_ids())
        with MemgraphStore(get_settings(), timeout=GRAPH_TIMEOUT_S) as graph:
            graph.ensure_schema()
            ids |= graph.document_ids()
        PostgresGraphSyncQueue(engine).add(sorted(ids))
    finally:
        engine.dispose()
    _log.info("graph rebuild queued: documents=%d", len(ids))
    return len(ids)

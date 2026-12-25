"""PostgreSQL queue of the documents whose graph data is out of date.

A trigger on ``legal_document`` fills it (migration ``d2e8b5f0a471``). A row stays until
the graph holds the change, so a failed removal is visible here and runs again.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import Engine, delete, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from data.models import GraphSyncRow

__all__ = ["PostgresGraphSyncQueue", "QueueItem"]

# Longest stored error name: matches the column graph_sync.last_error (String(128)).
_MAX_ERROR = 128
# Rows of one INSERT: keeps the statement far below the limit of 65,535 parameters.
_INSERT_ROWS = 10_000


@dataclass(frozen=True)
class QueueItem:
    """One document to sync. ``version`` changes when the document changes again."""

    document_id: str
    version: int


class PostgresGraphSyncQueue:
    """The queue. One worker reads it at a time (the caller holds a lock)."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def now(self) -> datetime:
        """The database clock, to mark the start of a run."""
        with Session(self._engine) as session:
            return session.execute(select(func.clock_timestamp())).scalar_one()

    def next(self, run_start: datetime) -> QueueItem | None:
        """The next document not yet tried since *run_start*; failed ones come last."""
        stmt = (
            select(GraphSyncRow.document_id, GraphSyncRow.version)
            .where(
                or_(
                    GraphSyncRow.last_attempt_at.is_(None),
                    GraphSyncRow.last_attempt_at < run_start,
                )
            )
            .order_by(GraphSyncRow.attempts, GraphSyncRow.queued_at, GraphSyncRow.document_id)
            .limit(1)
        )
        with Session(self._engine) as session:
            row = session.execute(stmt).one_or_none()
        return None if row is None else QueueItem(row[0], row[1])

    def done(self, item: QueueItem) -> None:
        """Remove the item, unless the document changed after the item was read."""
        with Session(self._engine) as session, session.begin():
            session.execute(
                delete(GraphSyncRow)
                .where(
                    GraphSyncRow.document_id == item.document_id,
                    GraphSyncRow.version == item.version,
                )
                .execution_options(synchronize_session=False)
            )

    def failed(self, item: QueueItem, error: str) -> None:
        """Keep the item and record the error name (never a message)."""
        with Session(self._engine) as session, session.begin():
            session.execute(
                update(GraphSyncRow)
                .where(
                    GraphSyncRow.document_id == item.document_id,
                    GraphSyncRow.version == item.version,
                )
                .values(
                    attempts=GraphSyncRow.attempts + 1,
                    last_attempt_at=func.clock_timestamp(),
                    last_error=error[:_MAX_ERROR],
                )
                .execution_options(synchronize_session=False)
            )

    def add(self, document_ids: Sequence[str]) -> None:
        """Queue documents again, for example all of them for a rebuild."""
        fresh = {"queued_at": func.now(), "attempts": 0, "last_attempt_at": None}
        with Session(self._engine) as session, session.begin():
            for start in range(0, len(document_ids), _INSERT_ROWS):
                part = document_ids[start : start + _INSERT_ROWS]
                stmt = insert(GraphSyncRow).values([{"document_id": d} for d in part])
                session.execute(
                    stmt.on_conflict_do_update(
                        index_elements=[GraphSyncRow.document_id],
                        set_={"version": GraphSyncRow.version + 1, "last_error": None, **fresh},
                    )
                )

    def pending(self) -> int:
        """How many documents wait."""
        with Session(self._engine) as session:
            return session.execute(select(func.count()).select_from(GraphSyncRow)).scalar_one()

"""PostgreSQL store of the failed-task registry.

A direct integration beside ``PostgresAnswerStore`` (ADR-0014). Each call reads
the tenant from the tenant context once and opens its own READ COMMITTED session.
Writes set ``lock_timeout`` to ``LOCK_TIMEOUT``. The RLS hook (``apply_tenant_rls``)
sets ``app.current_tenant`` at transaction begin from the same context; the
constructor registers it if the engine does not have it yet.

A ``SQLAlchemyError`` maps to ``FailedTaskStoreError`` with the operation and the
SQLSTATE only, raised ``from None``. The database error is not chained and not
logged, because its DETAIL can hold task arguments.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from uuid import UUID

from sqlalchemy import Engine, event, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from sqlalchemy.sql import func, select
from sqlalchemy.sql.dml import ReturningUpdate

from core.failed_tasks import (
    FailedTask,
    FailedTaskStoreError,
    validate_list_limit,
    validate_record,
)
from core.security import PrincipalRequiredError, get_current_tenant
from plugins.relational_db.postgres import _set_tenant_setting, apply_tenant_rls
from plugins.relational_db.tenant_models import FailedTaskRow

_log = logging.getLogger(__name__)

__all__ = ["PostgresFailedTaskStore"]

ISOLATION = {"isolation_level": "READ COMMITTED"}
LOCK_TIMEOUT = "5s"
STATE_FAILED = "failed"
STATE_REQUEUED = "requeued"
_SET_LOCK_TIMEOUT = text(f"SET LOCAL lock_timeout = '{LOCK_TIMEOUT}'")
_PURGE = text("SELECT public.purge_failed_tasks(:days, :batch)")


def _sqlstate(error: SQLAlchemyError) -> str | None:
    orig = getattr(error, "orig", None)
    code = getattr(orig, "sqlstate", None) or getattr(orig, "pgcode", None)
    return code if isinstance(code, str) else None


@contextmanager
def _store_errors(operation: str) -> Iterator[None]:
    """Map database errors to ``FailedTaskStoreError``; log the operation and SQLSTATE only."""
    try:
        yield
    except SQLAlchemyError as exc:
        sqlstate = _sqlstate(exc)
        _log.warning("failed task store failed: operation=%s sqlstate=%s", operation, sqlstate)
        raise FailedTaskStoreError(operation, sqlstate) from None


def _require_tenant() -> str:
    tenant = get_current_tenant()
    if not tenant:
        raise PrincipalRequiredError("no tenant is set")
    return tenant


def _to_task(row: FailedTaskRow) -> FailedTask:
    return FailedTask(
        id=row.id,
        task_id=row.task_id,
        task_name=row.task_name,
        tenant_id=row.tenant_id,
        args=dict(row.args),
        error_class=row.error_class,
        reason_code=row.reason_code,
        state=row.state,
        created_at=row.created_at,
        retried_at=row.retried_at,
    )


def requeue_statement(task: UUID, tenant: str) -> ReturningUpdate[FailedTaskRow]:
    """Return the atomic UPDATE of ``mark_requeued`` (only a ``failed`` row matches)."""
    return (
        update(FailedTaskRow)
        .where(
            FailedTaskRow.id == task,
            FailedTaskRow.tenant_id == tenant,
            FailedTaskRow.state == STATE_FAILED,
        )
        .values(state=STATE_REQUEUED, retried_at=func.now())
        .returning(FailedTaskRow)
    )


class PostgresFailedTaskStore:
    """Failed-task registry on PostgreSQL. The tenant comes from the tenant context."""

    def __init__(self, engine: Engine) -> None:
        if not event.contains(engine, "begin", _set_tenant_setting):
            apply_tenant_rls(engine)
        self._engine = engine

    def _session(self) -> Session:
        return Session(self._engine, expire_on_commit=False)

    @staticmethod
    def _begin(session: Session, *, write: bool) -> None:
        session.connection(execution_options=ISOLATION)
        if write:
            session.execute(_SET_LOCK_TIMEOUT)

    def record(
        self,
        task_id: str,
        task_name: str,
        args: Mapping[str, str],
        error_class: str,
        reason_code: str,
    ) -> bool:
        """Insert one failure row; return ``False`` when the ``task_id`` is already stored."""
        tenant = _require_tenant()
        validate_record(task_id, task_name, args, error_class, reason_code)
        stmt = (
            pg_insert(FailedTaskRow)
            .values(
                task_id=task_id,
                task_name=task_name,
                tenant_id=tenant,
                args=dict(args),
                error_class=error_class,
                reason_code=reason_code,
            )
            .on_conflict_do_nothing(index_elements=[FailedTaskRow.task_id])
            .returning(FailedTaskRow.id)
        )
        with _store_errors("record"), self._session() as session:
            self._begin(session, write=True)
            inserted = session.execute(stmt).first() is not None
            session.commit()
        return inserted

    def list_failed(self, limit: int = 50) -> list[FailedTask]:
        """Return failures of the current tenant, newest first."""
        validate_list_limit(limit)
        tenant = _require_tenant()
        stmt = (
            select(FailedTaskRow)
            .where(FailedTaskRow.tenant_id == tenant)
            .order_by(FailedTaskRow.created_at.desc(), FailedTaskRow.id.desc())
            .limit(limit)
        )
        with _store_errors("list_failed"), self._session() as session:
            self._begin(session, write=False)
            return [_to_task(row) for row in session.execute(stmt).scalars()]

    def mark_requeued(self, failed_task_id: UUID) -> FailedTask | None:
        """Flip one ``failed`` row to ``requeued``; ``None`` when no such row is left."""
        tenant = _require_tenant()
        stmt = requeue_statement(failed_task_id, tenant)
        with _store_errors("mark_requeued"), self._session() as session:
            self._begin(session, write=True)
            row = session.execute(stmt).scalar_one_or_none()
            session.commit()
            return None if row is None else _to_task(row)

    def purge_expired(self, retention_days: int, batch: int) -> int:
        """Delete at most ``batch`` expired rows of all tenants (one transaction)."""
        with _store_errors("purge_expired"), self._session() as session:
            self._begin(session, write=True)
            count = session.execute(_PURGE, {"days": retention_days, "batch": batch}).scalar_one()
            session.commit()
        return int(count)

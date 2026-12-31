"""PostgreSQL adapter of the ``ProgressStore`` port.

A direct integration beside ``PostgresAnswerStore`` (ADR-0014). Each call reads the
tenant from the tenant context once and opens its own READ COMMITTED session. Writes set
``lock_timeout`` to ``LOCK_TIMEOUT``. The RLS hook (``apply_tenant_rls``) sets
``app.current_tenant`` at transaction begin from the same context; the constructor
registers it if the engine does not have it yet. Every statement also filters by user.

``lawbyai_app`` has no UPDATE on ``procedure_progress``: a new tick on a newer revision
deletes the old row and inserts a new one in one transaction.

A ``SQLAlchemyError`` maps to ``ProgressStoreError`` with the operation and the SQLSTATE
only, raised ``from None``: the DETAIL of the database error can name the user.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import Delete, Engine, delete, event, func, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from core.progress import (
    Progress,
    ProgressStoreError,
    StepTick,
    validate_revision,
    validate_slug,
    validate_step_ref,
)
from core.security import PrincipalRequiredError, get_current_tenant
from data.models import Procedure, ProcedureStep
from plugins.relational_db.postgres import _set_tenant_setting, apply_tenant_rls
from plugins.relational_db.tenant_models import ProgressRow

_log = logging.getLogger(__name__)

__all__ = ["PostgresProgressStore"]

ISOLATION = {"isolation_level": "READ COMMITTED"}
LOCK_TIMEOUT = "5s"
_SET_LOCK_TIMEOUT = text(f"SET LOCAL lock_timeout = '{LOCK_TIMEOUT}'")
_PURGE = text("SELECT public.purge_expired_progress(:days, :batch)")


def _sqlstate(error: SQLAlchemyError) -> str | None:
    orig = getattr(error, "orig", None)
    code = getattr(orig, "sqlstate", None) or getattr(orig, "pgcode", None)
    return code if isinstance(code, str) else None


@contextmanager
def _store_errors(operation: str) -> Iterator[None]:
    """Map database errors to ``ProgressStoreError``; log the operation and SQLSTATE only."""
    try:
        yield
    except SQLAlchemyError as exc:
        sqlstate = _sqlstate(exc)
        _log.warning("progress store failed: operation=%s sqlstate=%s", operation, sqlstate)
        raise ProgressStoreError(operation, sqlstate) from None


def delete_ticks(tenant: str, user_id: str, slug: str) -> Delete:
    """Every tick of one user on one procedure."""
    procedure_id = select(Procedure.id).where(Procedure.slug == slug).scalar_subquery()
    stmt = delete(ProgressRow).where(
        ProgressRow.tenant_id == tenant,
        ProgressRow.user_id == user_id,
        ProgressRow.procedure_id == procedure_id,
    )
    return stmt.execution_options(synchronize_session=False)


def _require_tenant() -> str:
    tenant = get_current_tenant()
    if not tenant:
        raise PrincipalRequiredError("no tenant is set")
    return tenant


class PostgresProgressStore:
    """``ProgressStore`` on PostgreSQL. The tenant comes from the tenant context."""

    def __init__(self, engine: Engine) -> None:
        if not event.contains(engine, "begin", _set_tenant_setting):
            apply_tenant_rls(engine)
        self._engine = engine

    @contextmanager
    def _write(self, operation: str) -> Iterator[Session]:
        """One write transaction: commit at the end, roll back on every error."""
        with _store_errors(operation), Session(self._engine) as session:
            session.connection(execution_options=ISOLATION)
            session.execute(_SET_LOCK_TIMEOUT)
            yield session
            session.commit()

    def confirm(self, user_id: str, slug: str, step_key: str, revision: int) -> bool:
        """Tick a step; ``False`` when *revision* or *step_key* is not current any more."""
        tenant = _require_tenant()
        validate_step_ref(slug, step_key)
        validate_revision(revision)
        current = (
            select(Procedure.id)
            .join(ProcedureStep, ProcedureStep.procedure_id == Procedure.id)
            .where(
                Procedure.slug == slug,
                Procedure.revision == revision,
                ProcedureStep.key == step_key,
            )
        )
        with self._write("confirm") as session:
            procedure_id = session.execute(current).scalar_one_or_none()
            if procedure_id is None:
                return False
            session.execute(
                delete(ProgressRow).where(
                    ProgressRow.tenant_id == tenant,
                    ProgressRow.user_id == user_id,
                    ProgressRow.procedure_id == procedure_id,
                    ProgressRow.step_key == step_key,
                    ProgressRow.revision < revision,
                )
            )
            stmt = pg_insert(ProgressRow).values(
                tenant_id=tenant,
                user_id=user_id,
                procedure_id=procedure_id,
                step_key=step_key,
                revision=revision,
            )
            session.execute(stmt.on_conflict_do_nothing())
        return True

    def withdraw(self, user_id: str, slug: str, step_key: str) -> None:
        """Remove the tick of a step. A missing tick is not an error."""
        tenant = _require_tenant()
        validate_step_ref(slug, step_key)
        procedure_id = select(Procedure.id).where(Procedure.slug == slug).scalar_subquery()
        stmt = delete(ProgressRow).where(
            ProgressRow.tenant_id == tenant,
            ProgressRow.user_id == user_id,
            ProgressRow.procedure_id == procedure_id,
            ProgressRow.step_key == step_key,
        )
        with self._write("withdraw") as session:
            session.execute(stmt.execution_options(synchronize_session=False))

    def clear(self, user_id: str, slug: str) -> None:
        """Remove every tick of one procedure. No ticks is not an error."""
        tenant = _require_tenant()
        validate_slug(slug)
        with self._write("clear") as session:
            session.execute(delete_ticks(tenant, user_id, slug))

    def list_for_user(self, user_id: str) -> Progress:
        """Return every tick of this user; the procedure with the newest tick is first."""
        tenant = get_current_tenant()
        if not tenant:
            return {}
        newest = func.max(ProgressRow.confirmed_at).over(partition_by=ProgressRow.procedure_id)
        stmt = (
            select(
                Procedure.slug,
                ProgressRow.step_key,
                ProgressRow.revision,
                ProgressRow.confirmed_at,
            )
            .join(Procedure, Procedure.id == ProgressRow.procedure_id)
            .where(ProgressRow.tenant_id == tenant, ProgressRow.user_id == user_id)
            .order_by(newest.desc(), Procedure.slug, ProgressRow.step_key)
        )
        progress: Progress = {}
        with _store_errors("list_for_user"), Session(self._engine) as session:
            for row in session.execute(stmt):
                tick = StepTick(revision=row.revision, confirmed_at=row.confirmed_at)
                progress.setdefault(row.slug, {})[row.step_key] = tick
        return progress

    def purge_expired(self, retention_days: int, batch: int) -> int:
        """Delete at most *batch* expired ticks of all tenants (one transaction)."""
        with self._write("purge_expired") as session:
            count = session.execute(_PURGE, {"days": retention_days, "batch": batch}).scalar_one()
        return int(count)

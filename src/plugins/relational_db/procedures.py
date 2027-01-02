"""PostgreSQL adapter of the ``ProcedureRepository`` port.

A direct integration beside ``PostgreSQLStore`` (ADR-0014), not a method of it:
procedures are a separate aggregate. Each call opens its own session. Reads
return frozen pydantic objects, so nothing lazy-loads after the session closes.

The ``procedure`` row and its steps hold the newest approved revision. Its ``revision``
is NULL while the procedure has drafts only; then no read returns it.

``save`` runs in one READ COMMITTED transaction with ``lock_timeout`` set to
``LOCK_TIMEOUT``, in this order:

1. ``INSERT ... ON CONFLICT (slug) DO UPDATE SET slug = EXCLUDED.slug RETURNING id``.
   This locks the row, also for a new slug.
2. Read the newest revision row: its number, actor, state and the content compare
   (``Procedure.content()``, jsonb equality). With ``only_if_owner``, if it exists and
   its actor differs from the caller, roll back and return ``skipped=True``. If the
   content is equal, roll back: no write, and the state and ``updated_at`` stay.
3. Insert the next revision row with the actor, as a draft or approved.
4. If approved, publish it: replace the steps and update the ``procedure`` row.

``approve`` locks the same row, marks the revision and publishes it if it is newer than
the current one.

The repository never deletes a procedure: the revision foreign key is RESTRICT
and ``lawbyai_app`` has no DELETE on ``procedure``. Database errors (also a lock
timeout, SQLSTATE 55P03) and stored rows that fail validation map to
``ProcedureStoreError`` with the cause chained and no content in the message.
"""

from __future__ import annotations

import builtins
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from typing import Any

from pydantic import ValidationError
from sqlalchemy import Engine, Row, RowMapping, cast, delete, func, insert, select, text, update
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from core.procedures import (
    ImportResult,
    PendingDraft,
    Procedure,
    ProcedureStoreError,
    ProcedureSummary,
    RevisionDetail,
    RevisionInfo,
    RevisionState,
)
from data.models import Procedure as ProcedureRow
from data.models import ProcedureRevision, ProcedureStep

__all__ = ["PostgresProcedureRepository"]

ISOLATION = {"isolation_level": "READ COMMITTED"}
LOCK_TIMEOUT = "5s"
MAX_REVISION_LIMIT = 100
_SET_LOCK_TIMEOUT = text(f"SET LOCAL lock_timeout = '{LOCK_TIMEOUT}'")
_STEP_FIELDS = ("key", "text", "source_url", "last_checked", "verify_with_office", "text_pl")


# The columns of ``RevisionInfo``, by the same names.
_INFO_COLUMNS = (
    ProcedureRevision.revision,
    ProcedureRevision.actor,
    ProcedureRevision.created_at,
    ProcedureRevision.state,
    ProcedureRevision.approved_by,
    ProcedureRevision.approved_at,
)


@contextmanager
def _store_errors(operation: str) -> Iterator[None]:
    """Map database and row validation errors to ``ProcedureStoreError``.

    The message names the operation only. A lock timeout (SQLSTATE 55P03) is an
    ``OperationalError``, so it maps here too.
    """
    try:
        yield
    except (SQLAlchemyError, ValidationError) as exc:
        raise ProcedureStoreError(f"procedure store failed: {operation}") from exc


def _title_translations(procedure: Procedure) -> dict[str, Any]:
    return procedure.model_dump(mode="json", include={"translations"})["translations"]


def _lock_row(session: Session, procedure: Procedure) -> int:
    """Step 1: upsert the procedure row by slug and lock it; return its ``id``.

    A new row has no ``revision``, so no reader sees it before it is published.
    """
    stmt = pg_insert(ProcedureRow).values(
        slug=procedure.slug,
        title=procedure.title,
        aliases=list(procedure.aliases),
        schema_version=procedure.schema_version,
        translations=_title_translations(procedure),
    )
    stmt = stmt.on_conflict_do_update(
        index_elements=[ProcedureRow.slug], set_={"slug": stmt.excluded.slug}
    ).returning(ProcedureRow.id)
    return session.execute(stmt).scalar_one()


def _newest(
    session: Session, procedure_id: int, content: dict[str, Any]
) -> Row[int, str, str, bool] | None:
    """Step 2: return ``revision``, ``actor``, ``state`` and ``same`` of the newest revision."""
    same = ProcedureRevision.content == cast(content, JSONB)
    stmt = (
        select(
            ProcedureRevision.revision,
            ProcedureRevision.actor,
            ProcedureRevision.state,
            same.label("same"),
        )
        .where(ProcedureRevision.procedure_id == procedure_id)
        .order_by(ProcedureRevision.revision.desc())
        .limit(1)
    )
    return session.execute(stmt).one_or_none()


def _publish(session: Session, procedure_id: int, procedure: Procedure, revision: int) -> None:
    """Make *procedure* the content that readers see: its steps, then its row."""
    session.execute(delete(ProcedureStep).where(ProcedureStep.procedure_id == procedure_id))
    rows = [
        {
            "procedure_id": procedure_id,
            "position": position,
            **step.model_dump(exclude={"translations"}),
            "translations": step.model_dump(mode="json")["translations"],
        }
        for position, step in enumerate(procedure.steps)
    ]
    session.execute(insert(ProcedureStep), rows)
    session.execute(
        update(ProcedureRow)
        .where(ProcedureRow.id == procedure_id)
        .values(
            title=procedure.title,
            aliases=list(procedure.aliases),
            schema_version=procedure.schema_version,
            translations=_title_translations(procedure),
            revision=revision,
            updated_at=func.now(),
        )
    )


def _write(
    session: Session, procedure: Procedure, actor: str, *, only_if_owner: bool, approved: bool
) -> ImportResult:
    """Run the import order; leave the commit or rollback to the caller."""
    content = procedure.content()
    procedure_id = _lock_row(session, procedure)
    newest = _newest(session, procedure_id, content)
    if newest is not None:
        skipped = only_if_owner and newest.actor != actor
        if skipped or newest.same:
            return ImportResult(
                slug=procedure.slug,
                revision=newest.revision,
                state=RevisionState(newest.state),
                changed=False,
                skipped=skipped,
            )
    revision = 1 if newest is None else newest.revision + 1
    state = RevisionState.APPROVED if approved else RevisionState.DRAFT
    session.execute(
        insert(ProcedureRevision).values(
            procedure_id=procedure_id,
            revision=revision,
            content=content,
            actor=actor,
            state=state.value,
            approved_by=actor if approved else None,
            approved_at=func.now() if approved else None,
        )
    )
    if approved:
        _publish(session, procedure_id, procedure, revision)
    return ImportResult(slug=procedure.slug, revision=revision, state=state, changed=True)


def _approve(session: Session, slug: str, revision: int, approver: str) -> RevisionInfo | None:
    """Approve and publish one revision; leave the commit or rollback to the caller."""
    current = session.execute(
        select(ProcedureRow.id, ProcedureRow.revision)
        .where(ProcedureRow.slug == slug)
        .with_for_update()
    ).one_or_none()
    if current is None:
        return None
    where = (
        ProcedureRevision.procedure_id == current.id,
        ProcedureRevision.revision == revision,
    )
    row = session.execute(
        select(*_INFO_COLUMNS, ProcedureRevision.content).where(*where)
    ).one_or_none()
    if row is None or row.state == RevisionState.APPROVED:
        return None if row is None else _to_info(row)
    stmt = (
        update(ProcedureRevision)
        .where(*where)
        .values(state=RevisionState.APPROVED.value, approved_by=approver, approved_at=func.now())
        .returning(*_INFO_COLUMNS)
    )
    approved = _to_info(session.execute(stmt).one())
    if current.revision is None or revision > current.revision:
        _publish(session, current.id, Procedure.model_validate(row.content), revision)
    return approved


def _info_values(row: Row[*tuple[Any, ...]]) -> dict[str, Any]:
    return {column.key: getattr(row, column.key) for column in _INFO_COLUMNS}


def _to_info(row: Row[*tuple[Any, ...]]) -> RevisionInfo:
    return RevisionInfo(**_info_values(row))


def _to_procedure(rows: Sequence[RowMapping]) -> Procedure:
    """Build the frozen procedure from the join rows (one row per step, by position)."""
    head = rows[0]
    steps = [
        {
            **{field: row[field] for field in _STEP_FIELDS},
            "translations": row["step_translations"],
        }
        for row in rows
    ]
    return Procedure.model_validate(
        {
            "schema_version": head["schema_version"],
            "slug": head["slug"],
            "title": head["title"],
            "aliases": head["aliases"],
            "steps": steps,
            "revision": head["revision"],
            "translations": head["translations"],
        }
    )


def _check_limit(limit: int) -> None:
    if not 1 <= limit <= MAX_REVISION_LIMIT:
        raise ValueError(f"limit must be in 1..{MAX_REVISION_LIMIT}")


class PostgresProcedureRepository:
    """``ProcedureRepository`` on the ``procedure``, ``procedure_step`` and revision tables."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def save(
        self,
        procedure: Procedure,
        actor: str,
        *,
        only_if_owner: bool = False,
        approved: bool = False,
    ) -> ImportResult:
        """Store *procedure* as the next draft by *actor*, or write nothing if identical.

        With *approved* the new revision is approved by *actor* and published at once.

        With *only_if_owner*, if the newest revision was written by another actor,
        nothing is written and the result has ``skipped=True`` (checked under the row lock).
        Raises ``ProcedureStoreError`` on a database failure; then nothing is written.
        """
        with _store_errors("save"), Session(self._engine) as session:
            session.connection(execution_options=ISOLATION)
            session.execute(_SET_LOCK_TIMEOUT)
            result = _write(
                session, procedure, actor, only_if_owner=only_if_owner, approved=approved
            )
            if result.changed:
                session.commit()
            else:  # equal content or an owner skip: nothing to write
                session.rollback()
            return result

    def approve(self, slug: str, revision: int, approver: str) -> RevisionInfo | None:
        """Approve one revision and return it, or ``None`` if unknown.

        It is published if it is newer than the current revision. An approved revision is
        returned unchanged. Raises ``ProcedureStoreError`` on a database failure or content
        that fails validation; then nothing is written.
        """
        with _store_errors("approve"), Session(self._engine) as session:
            session.connection(execution_options=ISOLATION)
            session.execute(_SET_LOCK_TIMEOUT)
            result = _approve(session, slug, revision, approver)
            session.commit()
            return result

    def list_drafts(self, limit: int) -> builtins.list[PendingDraft]:
        """Return up to *limit* drafts newer than the approved revision, newest first.

        Raises ``ValueError`` if *limit* is outside 1..100 (a programming error) and
        ``ProcedureStoreError`` on a database failure (cause chained).
        """
        _check_limit(limit)
        stmt = (
            select(
                ProcedureRow.slug,
                ProcedureRow.revision.label("current_revision"),
                *_INFO_COLUMNS,
            )
            .join(ProcedureRow, ProcedureRevision.procedure_id == ProcedureRow.id)
            .where(
                ProcedureRevision.state == RevisionState.DRAFT.value,
                ProcedureRevision.revision > func.coalesce(ProcedureRow.revision, 0),
            )
            .order_by(ProcedureRevision.id.desc())
            .limit(limit)
        )
        with _store_errors("list_drafts"), Session(self._engine) as session:
            rows = session.execute(stmt).all()
        return [
            PendingDraft(slug=row.slug, current_revision=row.current_revision, **_info_values(row))
            for row in rows
        ]

    def get(self, slug: str) -> Procedure | None:
        """Return the newest approved revision, or ``None`` if there is none.

        One join statement, so a reader never mixes an old title with new steps.
        Raises ``ProcedureStoreError`` on a database failure or a stored row that
        fails validation (cause chained, no content in the message).
        """
        stmt = (
            select(
                ProcedureRow.slug,
                ProcedureRow.title,
                ProcedureRow.aliases,
                ProcedureRow.schema_version,
                ProcedureRow.revision,
                ProcedureRow.translations,
                *(getattr(ProcedureStep, field) for field in _STEP_FIELDS),
                ProcedureStep.translations.label("step_translations"),
            )
            .join(ProcedureStep, ProcedureStep.procedure_id == ProcedureRow.id)
            .where(ProcedureRow.slug == slug)
            .order_by(ProcedureStep.position)
        )
        with _store_errors("get"), Session(self._engine) as session:
            rows = session.execute(stmt).mappings().all()
            return _to_procedure(rows) if rows else None

    def list(self) -> builtins.list[ProcedureSummary]:
        """Return a summary of every procedure with an approved revision, sorted by slug."""
        stmt = (
            select(
                ProcedureRow.slug,
                ProcedureRow.title,
                ProcedureRow.aliases,
                ProcedureRow.revision,
                ProcedureRow.updated_at,
                ProcedureRow.translations,
            )
            .where(ProcedureRow.revision.is_not(None))
            .order_by(ProcedureRow.slug)
        )
        with _store_errors("list"), Session(self._engine) as session:
            rows = session.execute(stmt).all()
        return [
            ProcedureSummary(
                slug=row.slug,
                title=row.title,
                aliases=row.aliases,
                revision=row.revision,
                updated_at=row.updated_at,
                translations=row.translations,
            )
            for row in rows
        ]

    def get_revision(self, slug: str, revision: int) -> RevisionDetail | None:
        """Return one revision of *slug* with its content, or ``None`` if unknown.

        The model defaults fill the keys that an older row does not have. Raises
        ``ProcedureStoreError`` on a database failure or content that fails validation
        (cause chained, no content in the message).
        """
        stmt = (
            select(
                *_INFO_COLUMNS,
                ProcedureRevision.content,
            )
            .join(ProcedureRow, ProcedureRevision.procedure_id == ProcedureRow.id)
            .where(ProcedureRow.slug == slug, ProcedureRevision.revision == revision)
        )
        with _store_errors("get_revision"), Session(self._engine) as session:
            row = session.execute(stmt).one_or_none()
            if row is None:
                return None
            return RevisionDetail(
                **_info_values(row),
                procedure=Procedure.model_validate({**row.content, "revision": row.revision}),
            )

    def list_revisions(self, slug: str, limit: int) -> builtins.list[RevisionInfo]:
        """Return up to *limit* revisions of *slug*, newest first; ``[]`` if unknown.

        Raises ``ValueError`` if *limit* is outside 1..100 (a programming error) and
        ``ProcedureStoreError`` on a database failure (cause chained, no slug in the message).
        """
        _check_limit(limit)
        stmt = (
            select(*_INFO_COLUMNS)
            .join(ProcedureRow, ProcedureRevision.procedure_id == ProcedureRow.id)
            .where(ProcedureRow.slug == slug)
            .order_by(ProcedureRevision.revision.desc())
            .limit(limit)
        )
        with _store_errors("list_revisions"), Session(self._engine) as session:
            rows = session.execute(stmt).all()
        return [_to_info(row) for row in rows]

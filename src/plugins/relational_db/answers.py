"""PostgreSQL adapter of the ``AnswerStore`` port.

A direct integration beside ``PostgreSQLStore`` (ADR-0014). Each call reads the
tenant from the tenant context once and opens its own session: READ COMMITTED
for writes, REPEATABLE READ for ``get`` and ``list_for_user`` (answer rows and
citations from one snapshot). Writes set ``lock_timeout`` to ``LOCK_TIMEOUT``. The RLS hook
(``apply_tenant_rls``) sets ``app.current_tenant`` at transaction begin from the
same context; the constructor registers it if the engine does not have it yet.

``save`` writes the answer and all citations in one transaction. Deleting an
answer removes its citations by the foreign key cascade (``lawbyai_app`` has no
DELETE on ``citation``).

A ``SQLAlchemyError`` maps to ``AnswerStoreError`` with the operation and the
SQLSTATE only, raised ``from None``. The database error is not chained and not
logged, because its DETAIL can hold a question or a quote. The log line holds
the operation and the SQLSTATE.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from typing import Any
from uuid import UUID

from sqlalchemy import Engine, delete, event, insert, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from core.answers import (
    AnswerStoreError,
    ProcedureRef,
    StoredAnswer,
    validate_answer,
    validate_list_limit,
)
from core.citations import Answer, Citation, NoReliableAnswer
from core.security import PrincipalRequiredError, get_current_tenant
from plugins.relational_db.postgres import _set_tenant_setting, apply_tenant_rls
from plugins.relational_db.progress import delete_ticks
from plugins.relational_db.tenant_models import AnswerRow, CitationRow

_log = logging.getLogger(__name__)

__all__ = ["PostgresAnswerStore"]

ISOLATION = {"isolation_level": "READ COMMITTED"}
READ_ISOLATION = {"isolation_level": "REPEATABLE READ"}
LOCK_TIMEOUT = "5s"
KIND_ANSWER = "answer"
KIND_NO_ANSWER = "no_reliable_answer"
_SET_LOCK_TIMEOUT = text(f"SET LOCAL lock_timeout = '{LOCK_TIMEOUT}'")
_PURGE = text("SELECT public.purge_expired_answers(:days, :batch)")


def _sqlstate(error: SQLAlchemyError) -> str | None:
    orig = getattr(error, "orig", None)
    code = getattr(orig, "sqlstate", None) or getattr(orig, "pgcode", None)
    return code if isinstance(code, str) else None


@contextmanager
def _store_errors(operation: str) -> Iterator[None]:
    """Map database errors to ``AnswerStoreError``; log the operation and SQLSTATE only."""
    try:
        yield
    except SQLAlchemyError as exc:
        sqlstate = _sqlstate(exc)
        _log.warning("answer store failed: operation=%s sqlstate=%s", operation, sqlstate)
        raise AnswerStoreError(operation, sqlstate) from None


def _require_tenant() -> str:
    tenant = get_current_tenant()
    if not tenant:
        raise PrincipalRequiredError("no tenant is set")
    return tenant


def _citations_of(result: Answer | NoReliableAnswer) -> tuple[Citation, ...]:
    return result.citations if isinstance(result, Answer) else result.closest_sources


def _answer_values(
    tenant: str,
    user_id: str,
    question: str,
    result: Answer | NoReliableAnswer,
    procedure: ProcedureRef | None,
) -> dict[str, Any]:
    is_answer = isinstance(result, Answer)
    return {
        "tenant_id": tenant,
        "user_id": user_id,
        "question": question,
        "kind": KIND_ANSWER if is_answer else KIND_NO_ANSWER,
        "confidence": result.confidence if isinstance(result, Answer) else None,
        "notice": result.notice,
        "procedure_slug": procedure.slug if procedure else None,
        "procedure_revision": procedure.revision if procedure else None,
    }


def _citation_rows(
    tenant: str, answer_id: UUID, citations: Sequence[Citation]
) -> list[dict[str, Any]]:
    return [
        {
            "answer_id": answer_id,
            "tenant_id": tenant,
            "position": position,
            "source_url": citation.source_url,
            "quote": citation.quote,
            "confidence": citation.confidence,
            "law": citation.law,
            "article": citation.article,
            "paragraph": citation.paragraph,
            "document_id": citation.document_id,
            "verify_with_office": citation.verify_with_office,
            "last_checked": citation.last_checked,
        }
        for position, citation in enumerate(citations)
    ]


def _to_citation(row: CitationRow) -> Citation:
    return Citation(
        source_url=row.source_url,
        quote=row.quote,
        confidence=row.confidence,
        law=row.law,
        article=row.article,
        paragraph=row.paragraph,
        document_id=row.document_id,
        verify_with_office=row.verify_with_office,
        last_checked=row.last_checked,
    )


def _to_result(row: AnswerRow, citations: Sequence[Citation]) -> Answer | NoReliableAnswer:
    if row.kind == KIND_ANSWER and row.confidence is not None:
        return Answer(citations=tuple(citations), confidence=row.confidence, notice=row.notice)
    return NoReliableAnswer(closest_sources=tuple(citations), notice=row.notice)


def _load_citations(session: Session, ids: Sequence[UUID]) -> dict[UUID, list[Citation]]:
    """Second query of a read: the citations of *ids* in position order."""
    grouped: dict[UUID, list[Citation]] = {answer_id: [] for answer_id in ids}
    if not ids:
        return grouped
    stmt = (
        select(CitationRow)
        .where(CitationRow.answer_id.in_(list(ids)))
        .order_by(CitationRow.answer_id, CitationRow.position)
    )
    for row in session.execute(stmt).scalars():
        grouped[row.answer_id].append(_to_citation(row))
    return grouped


def _procedure_of(row: AnswerRow) -> ProcedureRef | None:
    if row.procedure_slug is None or row.procedure_revision is None:
        return None
    return ProcedureRef(row.procedure_slug, row.procedure_revision)


def _stored(rows: Sequence[AnswerRow], grouped: dict[UUID, list[Citation]]) -> list[StoredAnswer]:
    return [
        StoredAnswer(
            id=row.id,
            user_id=row.user_id,
            question=row.question,
            result=_to_result(row, grouped[row.id]),
            created_at=row.created_at,
            procedure=_procedure_of(row),
        )
        for row in rows
    ]


class PostgresAnswerStore:
    """``AnswerStore`` on PostgreSQL. The tenant comes from the tenant context."""

    def __init__(self, engine: Engine) -> None:
        if not event.contains(engine, "begin", _set_tenant_setting):
            apply_tenant_rls(engine)
        self._engine = engine

    def _write_session(self) -> Session:
        return Session(self._engine, expire_on_commit=False)

    @staticmethod
    def _begin(session: Session, *, write: bool) -> None:
        session.connection(execution_options=ISOLATION if write else READ_ISOLATION)
        if write:
            session.execute(_SET_LOCK_TIMEOUT)

    def save(
        self,
        user_id: str,
        question: str,
        result: Answer | NoReliableAnswer,
        *,
        procedure: ProcedureRef | None = None,
    ) -> StoredAnswer:
        """Store the answer and its citations in one transaction."""
        tenant = _require_tenant()
        validate_answer(question, result, procedure=procedure)
        values = _answer_values(tenant, user_id, question, result, procedure)
        citations = _citations_of(result)
        with _store_errors("save"), self._write_session() as session:
            self._begin(session, write=True)
            stmt = insert(AnswerRow).values(**values).returning(AnswerRow.id, AnswerRow.created_at)
            row = session.execute(stmt).one()
            if citations:
                session.execute(insert(CitationRow), _citation_rows(tenant, row.id, citations))
            session.commit()
        return StoredAnswer(
            id=row.id,
            user_id=user_id,
            question=question,
            result=result,
            created_at=row.created_at,
            procedure=procedure,
        )

    def get(self, answer_id: UUID, user_id: str) -> StoredAnswer | None:
        """Return the answer of this user, or ``None``."""
        tenant = get_current_tenant()
        if not tenant:
            return None
        stmt = select(AnswerRow).where(
            AnswerRow.id == answer_id,
            AnswerRow.user_id == user_id,
            AnswerRow.tenant_id == tenant,
        )
        with _store_errors("get"), Session(self._engine) as session:
            self._begin(session, write=False)
            row = session.execute(stmt).scalar_one_or_none()
            if row is None:
                return None
            return _stored([row], _load_citations(session, [row.id]))[0]

    def list_for_user(self, user_id: str, limit: int = 20) -> list[StoredAnswer]:
        """Return answers of this user, newest first, citations in position order."""
        validate_list_limit(limit)
        tenant = get_current_tenant()
        if not tenant:
            return []
        stmt = select(AnswerRow).where(AnswerRow.user_id == user_id, AnswerRow.tenant_id == tenant)
        stmt = stmt.order_by(AnswerRow.created_at.desc(), AnswerRow.id.desc()).limit(limit)
        with _store_errors("list_for_user"), Session(self._engine) as session:
            self._begin(session, write=False)
            rows = list(session.execute(stmt).scalars())
            return _stored(rows, _load_citations(session, [row.id for row in rows]))

    def delete(self, answer_id: UUID, user_id: str) -> bool:
        """Delete one answer of this user; ``False`` when the user has no such answer.

        When it was the last answer for its procedure, the ticks of that procedure go in the
        same transaction. That is why the tick table is written here and not by its store.
        """
        tenant = _require_tenant()
        owner = (AnswerRow.tenant_id == tenant, AnswerRow.user_id == user_id)
        stmt = (
            delete(AnswerRow)
            .where(AnswerRow.id == answer_id, *owner)
            .returning(AnswerRow.procedure_slug)
            .execution_options(synchronize_session=False)
        )
        with _store_errors("delete"), self._write_session() as session:
            self._begin(session, write=True)
            row = session.execute(stmt).one_or_none()
            if row is None:
                return False
            slug = row.procedure_slug
            if slug is not None:
                others = select(AnswerRow.id).where(*owner, AnswerRow.procedure_slug == slug)
                if session.execute(others.limit(1)).first() is None:
                    session.execute(delete_ticks(tenant, user_id, slug))
            session.commit()
        return True

    def purge_expired(self, retention_days: int, batch: int) -> int:
        """Delete at most ``batch`` expired answers of all tenants (one transaction)."""
        with _store_errors("purge_expired"), self._write_session() as session:
            self._begin(session, write=True)
            count = session.execute(_PURGE, {"days": retention_days, "batch": batch}).scalar_one()
            session.commit()
        return int(count)

"""PostgreSQL side of the document version store (ADR-0007).

``record_versions`` runs in the transaction of a save by source URL, so a version row
and the document text commit together. ``PostgresVersionStore`` reads: every query joins
``legal_document`` and applies its read rule, so a foreign document looks like a missing one.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Engine, Select, select
from sqlalchemy.orm import Session
from sqlalchemy.sql import ColumnElement

from core.content_hash import content_hash
from core.document_versions import (
    ChangePage,
    DocumentChange,
    DocumentDiff,
    DocumentVersion,
    VersionNotFoundError,
    VersionRepository,
)
from core.documents import DocumentFilters, check_page_args
from core.security.tenant import tenant_context
from data.models import DocumentStatus, LegalDocument, LegalDocumentVersion
from plugins.relational_db.facets import filter_predicates
from plugins.relational_db.postgres import _readable_by, _resolve_tenant

# Most versions of one document that a call returns, newest first; bounds the timeline.
MAX_VERSIONS = 200


def _latest(session: Session, document_id: str) -> LegalDocumentVersion | None:
    stmt = (
        select(LegalDocumentVersion)
        .where(LegalDocumentVersion.document_id == document_id)
        .order_by(LegalDocumentVersion.number.desc())
        .limit(1)
    )
    return session.execute(stmt).scalar_one_or_none()


def record_versions(
    session: Session,
    repository: VersionRepository,
    document_id: str,
    texts: list[tuple[str, datetime]],
) -> None:
    """Add a version for each (text, time) that differs from the version before it.

    The caller holds the row lock of the document, and the row exists in the database.
    Raises ``VersionStoreError``; the caller must then roll back.
    """
    last = _latest(session, document_id)
    for text, created_at in texts:
        digest = content_hash(text)
        if last is not None and last.content_hash == digest:
            continue
        number = 1 if last is None else last.number + 1
        parent = None if last is None else last.commit_id
        last = LegalDocumentVersion(
            document_id=document_id,
            number=number,
            content_hash=digest,
            commit_id=repository.commit(
                document_id, number, text, parent=parent, created_at=created_at
            ),
            created_at=created_at,
        )
        session.add(last)


def _to_version(row: LegalDocumentVersion) -> DocumentVersion:
    return DocumentVersion(row.number, row.content_hash, row.commit_id, row.created_at)


def _visible(tenant: str | None, approved_only: bool) -> list[ColumnElement[bool]]:
    """The rows of *tenant*; with *approved_only*, without documents that wait for review."""
    approved = [LegalDocument.status == DocumentStatus.APPROVED.value] if approved_only else []
    return [_readable_by(tenant), *approved]


def _versions_stmt(
    document_id: str, tenant: str | None, approved_only: bool
) -> Select[LegalDocumentVersion]:
    return (
        select(LegalDocumentVersion)
        .join(LegalDocument, LegalDocument.id == LegalDocumentVersion.document_id)
        .where(LegalDocument.id == document_id, *_visible(tenant, approved_only))
    )


class PostgresVersionStore:
    """Read calls for versions and diffs. The tenant is resolved as in ``get_document``.

    With ``approved_only`` (a reader who is not an admin), a document that waits for review
    is treated as missing.
    """

    def __init__(self, engine: Engine, repository: VersionRepository) -> None:
        self._engine = engine
        self._repository = repository

    def list_versions(
        self, document_id: str, *, tenant_id: str | None = None, approved_only: bool = False
    ) -> list[DocumentVersion]:
        """Versions of a readable document, newest first, at most ``MAX_VERSIONS``.

        A missing or foreign document and a document with no version give ``[]``.
        """
        tenant = _resolve_tenant(tenant_id)
        stmt = (
            _versions_stmt(document_id, tenant, approved_only)
            .order_by(LegalDocumentVersion.number.desc())
            .limit(MAX_VERSIONS)
        )
        with tenant_context(tenant), Session(self._engine) as session:
            return [_to_version(row) for row in session.execute(stmt).scalars()]

    def list_changes(
        self,
        *,
        offset: int = 0,
        limit: int = 20,
        source: str | None = None,
        area: str | None = None,
        tenant_id: str | None = None,
        approved_only: bool = False,
    ) -> ChangePage:
        """Versions of all readable documents, newest first.

        ``source`` and ``area`` are exact matches on the document as it is now; ``None``
        means no filter.

        Raises ``ValueError`` for a page argument out of range or an unknown ``area``
        (``core.documents``).
        """
        check_page_args(offset, limit)
        tenant = _resolve_tenant(tenant_id)
        filters = filter_predicates(DocumentFilters(area=area))
        if source is not None:
            filters.append(LegalDocument.source == source)
        stmt = (
            select(
                LegalDocument.id,
                LegalDocument.title,
                LegalDocument.source,
                LegalDocument.tenant_id.is_(None),
                LegalDocumentVersion.number,
                LegalDocumentVersion.created_at,
            )
            .join(LegalDocument, LegalDocument.id == LegalDocumentVersion.document_id)
            .where(*_visible(tenant, approved_only), *filters)
            .order_by(LegalDocumentVersion.created_at.desc(), LegalDocumentVersion.id.desc())
            .offset(offset)
            .limit(limit + 1)  # one more row tells whether an older page exists
        )
        with tenant_context(tenant), Session(self._engine) as session:
            rows = [DocumentChange(*row) for row in session.execute(stmt)]
        return ChangePage(tuple(rows[:limit]), len(rows) > limit)

    def diff(
        self,
        document_id: str,
        old_number: int,
        new_number: int,
        *,
        tenant_id: str | None = None,
        approved_only: bool = False,
    ) -> DocumentDiff:
        """Compare two versions of a readable document.

        Raises ``VersionNotFoundError`` when the caller can read no such version, and
        ``VersionStoreError`` when the repository fails.
        """
        tenant = _resolve_tenant(tenant_id)
        stmt = _versions_stmt(document_id, tenant, approved_only).where(
            LegalDocumentVersion.number.in_((old_number, new_number))
        )
        with tenant_context(tenant), Session(self._engine) as session:
            found = {row.number: _to_version(row) for row in session.execute(stmt).scalars()}
        if old_number not in found or new_number not in found:
            raise VersionNotFoundError("Document version not found")
        old, new = found[old_number], found[new_number]
        text, truncated = self._repository.diff(old.commit_id, new.commit_id)
        return DocumentDiff(old, new, text, truncated)

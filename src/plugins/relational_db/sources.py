"""Distinct-source statement of ``legal_document`` for the Documents page filter."""

from __future__ import annotations

from typing import Any

from sqlalchemy import ScalarSelect, Select, func, literal, select
from sqlalchemy.orm import InstrumentedAttribute
from sqlalchemy.sql import ColumnElement

from core.documents import MAX_SOURCES
from data.models import DocumentStatus, LegalDocument


def _first_source(
    tenant: str | None, after: ColumnElement[Any] | None, approved_only: bool
) -> ScalarSelect[Any]:
    """Smallest source of one tenant value (after *after*), by one index lookup.

    ``ORDER BY tenant_id, source`` matches the index. ``min(source)`` does not use the
    index order when the tenant is NULL and reads every shared row.
    """
    tenant_id: InstrumentedAttribute[str | None] = LegalDocument.tenant_id
    stmt = (
        select(LegalDocument.source)
        .where(tenant_id.is_(None) if tenant is None else tenant_id == tenant)
        .order_by(tenant_id, LegalDocument.source)
        .limit(1)
    )
    if after is not None:
        stmt = stmt.where(LegalDocument.source > after)
    if approved_only:
        stmt = stmt.where(LegalDocument.status == DocumentStatus.APPROVED.value)
    return stmt.scalar_subquery()


def _next_source(
    tenant: str | None, after: ColumnElement[Any] | None, approved_only: bool
) -> ColumnElement[Any]:
    """Smallest readable source after *after*; ``least`` ignores a NULL (no more rows)."""
    shared = _first_source(None, after, approved_only)
    if tenant is None:
        return shared
    return func.least(shared, _first_source(tenant, after, approved_only))


def list_sources_stmt(tenant: str | None, *, approved_only: bool = False) -> Select[Any]:
    """Distinct sources of the shared and *tenant* rows, sorted, at most ``MAX_SOURCES``.

    A recursive query jumps from one source to the next one in
    ``ix_legal_document_tenant_source``. The cost grows with the number of sources, not
    with the number of rows, as it does for ``SELECT DISTINCT``. With *approved_only*, a
    source with no approved document is left out.
    """
    first = _next_source(tenant, None, approved_only)
    found = select(first.label("source"), literal(1).label("position")).cte("found", recursive=True)
    found = found.union_all(
        select(_next_source(tenant, found.c.source, approved_only), found.c.position + 1).where(
            found.c.source.is_not(None), found.c.position < MAX_SOURCES
        )
    )
    return select(found.c.source).where(found.c.source.is_not(None)).order_by(found.c.position)

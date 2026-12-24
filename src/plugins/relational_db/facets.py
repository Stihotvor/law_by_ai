"""Filter predicates and the facet count statement over ``legal_document``."""

from __future__ import annotations

from typing import Any

from sqlalchemy import Select, case, func, select
from sqlalchemy.sql import ColumnElement

from core.documents import MAX_FACET_COUNTS, DocumentFilters
from data.models import LegalDocument

_FACETS = (LegalDocument.area, LegalDocument.jurisdiction, LegalDocument.doc_type)


def filter_predicates(filters: DocumentFilters | None) -> list[ColumnElement[bool]]:
    """One predicate for each filter that is set; the caller joins them with AND."""
    if filters is None:
        return []
    exact = (
        (LegalDocument.area, filters.area),
        (LegalDocument.jurisdiction, filters.jurisdiction),
        (LegalDocument.doc_type, filters.doc_type),
        (LegalDocument.status, filters.status),
    )
    preds: list[ColumnElement[bool]] = [
        column == value for column, value in exact if value is not None
    ]
    if filters.updated_from is not None:
        preds.append(LegalDocument.last_updated >= filters.updated_from)
    if filters.updated_before is not None:
        preds.append(LegalDocument.last_updated < filters.updated_before)
    return preds


def facet_counts_stmt(preds: list[ColumnElement[bool]]) -> Select[Any, Any, int]:
    """Counts of every facet in one scan: ``field``, ``value`` and ``documents``.

    ``GROUPING SETS`` groups by one facet at a time and gives NULL for the others,
    so ``coalesce`` is the value. A NULL value is a document without that facet.
    """
    value = func.coalesce(*_FACETS)
    # grouping(x) is 0 in the rows that are grouped by x.
    position = case(*((func.grouping(column) == 0, index) for index, column in enumerate(_FACETS)))
    field = case(*((func.grouping(column) == 0, column.key) for column in _FACETS))
    documents = func.count()
    return (
        select(field.label("field"), value.label("value"), documents.label("documents"))
        .where(*preds)
        .group_by(func.grouping_sets(*_FACETS))
        .having(value.is_not(None))
        .order_by(position, documents.desc(), value)
        .limit(MAX_FACET_COUNTS)
    )

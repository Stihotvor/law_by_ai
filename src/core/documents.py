"""Types and argument rules for the document store calls, the search filters and the facets.

No database access here. ``DocumentSummary`` has no tenant id on purpose:
the store derives ``shared`` from ``tenant_id IS NULL`` and the tenant id
never leaves the store. Errors name the argument, never its value.
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from enum import StrEnum

from data.models import DocumentStatus, LegalArea

# Largest page a caller may ask for; bounds the work and payload of one list call.
MAX_PAGE_SIZE = 50
# Largest offset; stops deep paging that makes the database scan many rows.
MAX_OFFSET = 10000
# Longest search text; bounds the cost of the text match.
MAX_QUERY_CHARS = 200
# Longest source filter; matches the column legal_document.source (String(256)).
MAX_SOURCE_CHARS = 256
# Most distinct sources offered in the source filter; bounds that list.
MAX_SOURCES = 100
# Each row of get_recent_changes holds a whole text, so one call must not load the table.
MAX_RECENT_CHANGES = 100
# Longest document type; matches the column legal_document.doc_type (String(128)).
MAX_DOC_TYPE_CHARS = 128
# Longest jurisdiction code; matches the column legal_document.jurisdiction (String(16)).
MAX_JURISDICTION_CHARS = 16
# Most facet counts in one answer; doc_type and jurisdiction have no fixed value list.
MAX_FACET_COUNTS = 300

ALLOWED_STATUSES: frozenset[str] = frozenset(s.value for s in DocumentStatus)
ALLOWED_AREAS: frozenset[str] = frozenset(a.value for a in LegalArea)


class SaveOutcome(StrEnum):
    """What a save by source URL did to the stored document."""

    NEW = "new"
    UPDATED = "updated"
    UNCHANGED = "unchanged"


@dataclass(frozen=True)
class SavedDocument:
    """Result of a save by source URL: the row id and what happened to the row."""

    document_id: str
    outcome: SaveOutcome


@dataclass(frozen=True)
class DocumentSummary:
    """One row of the document list (no tenant id by design)."""

    id: str
    title: str
    source: str
    status: str
    last_updated: datetime
    shared: bool


@dataclass(frozen=True)
class DocumentPage:
    """One page of rows and the total number of matching rows."""

    rows: tuple[DocumentSummary, ...]
    total: int


@dataclass(frozen=True)
class DocumentFilters:
    """Exact-match search filters. The set ones are joined with AND; ``None`` is not set.

    ``updated_from`` is inclusive and ``updated_before`` is exclusive. Both compare with
    ``last_updated`` and need a time zone. A bad value raises ``ValueError``.
    """

    area: str | None = None
    jurisdiction: str | None = None
    doc_type: str | None = None
    status: str | None = None
    updated_from: datetime | None = None
    updated_before: datetime | None = None

    def __post_init__(self) -> None:
        check_area(self.area)
        _check_text("jurisdiction", self.jurisdiction, MAX_JURISDICTION_CHARS)
        _check_text("doc_type", self.doc_type, MAX_DOC_TYPE_CHARS)
        _check_status(self.status)
        _check_aware("updated_from", self.updated_from)
        _check_aware("updated_before", self.updated_before)
        if (
            self.updated_from is not None
            and self.updated_before is not None
            and self.updated_from >= self.updated_before
        ):
            raise ValueError("updated_from must be before updated_before")


@dataclass(frozen=True)
class FacetCount:
    """Number of matching documents that have *value* in the facet *field*."""

    field: str
    value: str
    count: int


def updated_range(first: date | None, last: date | None) -> tuple[datetime | None, datetime | None]:
    """``updated_from`` and ``updated_before`` for two optional UTC days, *last* included.

    A first day after the last day raises ``ValueError``.
    """
    if first is not None and last is not None and first > last:
        raise ValueError("first day must not be after the last day")
    if last == date.max:
        raise ValueError("last day is out of range")
    start = None if first is None else datetime.combine(first, time(), tzinfo=UTC)
    end = None if last is None else datetime.combine(last + timedelta(days=1), time(), tzinfo=UTC)
    return start, end


def _check_text(name: str, value: object, max_chars: int) -> None:
    if value is None:
        return
    if not isinstance(value, str) or not 1 <= len(value) <= max_chars or "\x00" in value:
        raise ValueError(f"{name} is invalid")


def _check_aware(name: str, value: object) -> None:
    if value is None:
        return
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise ValueError(f"{name} must be a datetime with a time zone")


def check_area(area: object) -> None:
    """Raise ``ValueError`` unless *area* is ``None`` or a :class:`LegalArea` value."""
    if area is None:
        return
    if not isinstance(area, str) or area not in ALLOWED_AREAS:
        raise ValueError("area is invalid")


def _check_int(name: str, value: object, low: int, high: int) -> None:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an integer")
    if not low <= value <= high:
        raise ValueError(f"{name} out of range")


def _check_query(query: object) -> None:
    if not isinstance(query, str):
        raise ValueError("query must be a string")
    if len(query) > MAX_QUERY_CHARS or "\x00" in query:
        raise ValueError("query is invalid")


def _check_source(source: object) -> None:
    if source is None:
        return
    if not isinstance(source, str) or not 1 <= len(source) <= MAX_SOURCE_CHARS:
        raise ValueError("source is invalid")


def _check_status(status: object) -> None:
    if status is None:
        return
    if not isinstance(status, str) or status not in ALLOWED_STATUSES:
        raise ValueError("status is invalid")


def check_list_args(
    query: str,
    source: str | None,
    status: str | None,
    offset: int,
    limit: int,
    area: str | None = None,
) -> None:
    """Raise ``ValueError`` (argument name only) when an argument is bad."""
    _check_query(query)
    _check_source(source)
    _check_status(status)
    check_area(area)
    check_page_args(offset, limit)


def check_page_args(offset: int, limit: int) -> None:
    """Raise ``ValueError`` (argument name only) when a page argument is out of range."""
    _check_int("offset", offset, 0, MAX_OFFSET)
    _check_int("limit", limit, 1, MAX_PAGE_SIZE)

"""Types and argument rules for the document store calls.

No database access here. ``DocumentSummary`` has no tenant id on purpose:
the store derives ``shared`` from ``tenant_id IS NULL`` and the tenant id
never leaves the store. Errors name the argument, never its value.
"""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from data.models import DocumentStatus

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

ALLOWED_STATUSES: frozenset[str] = frozenset(s.value for s in DocumentStatus)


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
) -> None:
    """Raise ``ValueError`` (argument name only) when an argument is bad."""
    _check_query(query)
    _check_source(source)
    _check_status(status)
    check_page_args(offset, limit)


def check_page_args(offset: int, limit: int) -> None:
    """Raise ``ValueError`` (argument name only) when a page argument is out of range."""
    _check_int("offset", offset, 0, MAX_OFFSET)
    _check_int("limit", limit, 1, MAX_PAGE_SIZE)

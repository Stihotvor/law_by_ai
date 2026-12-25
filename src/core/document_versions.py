"""Types, errors and the repository port of the document version store (ADR-0007).

A version is one text of a document. The text is in the version repository; the
number, the hash, the commit id and the time are in the table ``document_version``.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol


class VersionStoreError(Exception):
    """The version repository failed. The message names the step only, never a path or text."""


class VersionNotFoundError(LookupError):
    """The caller can read no such version. A foreign document gives the same error."""


@dataclass(frozen=True)
class DocumentVersion:
    """One stored version. ``number`` starts at 1 for each document."""

    number: int
    content_hash: str
    commit_id: str
    created_at: datetime


@dataclass(frozen=True)
class DocumentDiff:
    """Difference between two versions as unified diff hunks, with no file header.

    ``truncated`` is true when the diff was longer than the limit and was cut at a line.
    """

    old: DocumentVersion
    new: DocumentVersion
    text: str
    truncated: bool


@dataclass(frozen=True)
class DocumentChange:
    """One entry of the list of recent changes: a version and the document it belongs to."""

    document_id: str
    title: str
    source: str
    shared: bool
    number: int
    created_at: datetime

    @property
    def is_new(self) -> bool:
        """True for the first version of a document, false for a later text."""
        return self.number == 1


@dataclass(frozen=True)
class ChangePage:
    """One page of changes, newest first, and whether older ones exist."""

    rows: tuple[DocumentChange, ...]
    has_more: bool


class VersionRepository(Protocol):
    """Port: stores document texts and compares them. Errors are ``VersionStoreError``."""

    def commit(
        self, document_id: str, number: int, text: str, *, parent: str | None, created_at: datetime
    ) -> str:
        """Store *text* as version *number* after the commit *parent*; return the commit id."""
        ...

    def diff(self, old_commit: str, new_commit: str) -> tuple[str, bool]:
        """Return the diff hunks and whether they were cut at the size limit."""
        ...

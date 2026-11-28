"""Stored answers: the record, the repository port and the service rules.

The tenant never travels as an argument. The adapter reads it from the
tenant context once per call. This module checks the rules that do not need
a database (length caps, citation count, admin role, ranges) and then calls
the port. No I/O. The caps match the CHECK constraints of the migration.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from uuid import UUID

from core.citations import MAX_URL_LENGTH, Answer, Citation, NoReliableAnswer
from core.security import PrincipalRequiredError, get_current_tenant, require_admin_principal

MAX_QUESTION_LENGTH: int = 4000
MAX_QUOTE_LENGTH: int = 4000
MAX_LABEL_LENGTH: int = 200  # law, article, paragraph
MAX_NOTICE_LENGTH: int = 2000
MAX_CITATIONS: int = 100
MIN_LIST_LIMIT: int = 1
MAX_LIST_LIMIT: int = 100
MIN_RETENTION_DAYS: int = 30
MAX_RETENTION_DAYS: int = 3650
MIN_PURGE_BATCH: int = 1
MAX_PURGE_BATCH: int = 10000


@dataclass(frozen=True)
class StoredAnswer:
    """An answer as stored for one user."""

    id: UUID
    user_id: str
    question: str
    result: Answer | NoReliableAnswer
    created_at: datetime


class AnswerStoreError(Exception):
    """A store failure. Holds the operation and the SQLSTATE only, no data."""

    def __init__(self, operation: str, sqlstate: str | None = None) -> None:
        super().__init__(f"answer store failed: operation={operation} sqlstate={sqlstate}")
        self.operation = operation
        self.sqlstate = sqlstate


class AnswerStore(Protocol):
    """Repository port. The tenant comes from the tenant context."""

    def save(self, user_id: str, question: str, result: Answer | NoReliableAnswer) -> StoredAnswer:
        """Store the answer and its citations in one transaction."""
        ...

    def get(self, answer_id: UUID, user_id: str) -> StoredAnswer | None:
        """Return the answer of this user, or ``None``."""
        ...

    def list_for_user(
        self, user_id: str, limit: int, before: datetime | None
    ) -> list[StoredAnswer]:
        """Return answers of this user, newest first."""
        ...

    def erase_user(self, user_id: str) -> int:
        """Delete the answers of one user; return the count."""
        ...

    def erase_tenant(self) -> int:
        """Delete all answers of the current tenant; return the count."""
        ...

    def purge_expired(self, retention_days: int, batch: int) -> int:
        """Delete at most ``batch`` expired answers of all tenants."""
        ...


def _check_text(value: str | None, field: str, cap: int, *, required: bool) -> None:
    if value is None:
        return
    if required and not value.strip():
        raise ValueError(f"{field} must not be blank")
    if len(value) > cap:
        raise ValueError(f"{field} is longer than {cap} characters")


def _check_citation(citation: Citation) -> None:
    _check_text(citation.source_url, "source_url", MAX_URL_LENGTH, required=True)
    _check_text(citation.quote, "quote", MAX_QUOTE_LENGTH, required=True)
    _check_text(citation.law, "law", MAX_LABEL_LENGTH, required=False)
    _check_text(citation.article, "article", MAX_LABEL_LENGTH, required=False)
    _check_text(citation.paragraph, "paragraph", MAX_LABEL_LENGTH, required=False)


def _check_result(result: Answer | NoReliableAnswer) -> None:
    if isinstance(result, Answer):
        citations = result.citations
        if not citations:
            raise ValueError("an Answer needs at least one citation")
    else:
        citations = result.closest_sources
    if len(citations) > MAX_CITATIONS:
        raise ValueError(f"more than {MAX_CITATIONS} citations")
    _check_text(result.notice, "notice", MAX_NOTICE_LENGTH, required=True)
    for citation in citations:
        _check_citation(citation)


def _check_range(value: int, field: str, low: int, high: int) -> None:
    if not low <= value <= high:
        raise ValueError(f"{field} must be between {low} and {high}")


def _require_tenant() -> None:
    if get_current_tenant() is None:
        raise PrincipalRequiredError("no tenant is set")


class AnswerService:
    """Rules in front of the ``AnswerStore`` port."""

    def __init__(self, store: AnswerStore) -> None:
        self._store = store

    def save(self, user_id: str, question: str, result: Answer | NoReliableAnswer) -> StoredAnswer:
        """Store an answer for ``user_id`` in the current tenant.

        Raises:
            PrincipalRequiredError: no tenant is set.
            ValueError: blank question, a text over its cap, or a bad citation count.
            AnswerStoreError: the user is not in the tenant, or a DB error.
        """
        _require_tenant()
        _check_text(question, "question", MAX_QUESTION_LENGTH, required=True)
        _check_result(result)
        return self._store.save(user_id, question, result)

    def get(self, answer_id: UUID, user_id: str) -> StoredAnswer | None:
        """Return the answer, or ``None`` (missing, other user, other tenant)."""
        return self._store.get(answer_id, user_id)

    def list_for_user(
        self, user_id: str, limit: int = 20, before: datetime | None = None
    ) -> list[StoredAnswer]:
        """Return up to ``limit`` (1 to 100) answers of the user, newest first."""
        _check_range(limit, "limit", MIN_LIST_LIMIT, MAX_LIST_LIMIT)
        return self._store.list_for_user(user_id, limit, before)

    def erase_user(self, user_id: str) -> int:
        """Admin only: delete the answers of one user of the current tenant."""
        require_admin_principal()
        _require_tenant()
        return self._store.erase_user(user_id)

    def erase_tenant(self) -> int:
        """Admin only: delete all answers of the current tenant."""
        require_admin_principal()
        _require_tenant()
        return self._store.erase_tenant()

    def purge_expired(self, retention_days: int, batch: int = 1000) -> int:
        """Delete at most ``batch`` answers older than ``retention_days``, all tenants."""
        _check_range(retention_days, "retention_days", MIN_RETENTION_DAYS, MAX_RETENTION_DAYS)
        _check_range(batch, "batch", MIN_PURGE_BATCH, MAX_PURGE_BATCH)
        return self._store.purge_expired(retention_days, batch)

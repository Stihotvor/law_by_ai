"""Stored answers: the record, the repository port and the input rules.

The tenant never travels as an argument. The adapter reads it from the
tenant context once per call. The ``validate_*`` functions check the rules that
do not need a database (length caps, citation count, ranges); the adapter calls
them. No I/O. The caps match the CHECK constraints of the migration.
"""

import re
from dataclasses import dataclass
from datetime import datetime
from typing import NamedTuple, Protocol
from uuid import UUID

from core.citations import MAX_URL_LENGTH, Answer, Citation, NoReliableAnswer

# Input caps. The store checks them before it writes, so a bad value gives
# ValueError and not a database error. The migration repeats the same numbers
# as CHECK constraints for writers that skip the store. Change both together.
# MAX_DOCUMENT_ID_LENGTH is the width of the citation.document_id column.
MAX_QUESTION_LENGTH: int = 4000
MAX_QUOTE_LENGTH: int = 4000
MAX_LABEL_LENGTH: int = 200  # law, article, paragraph
MAX_NOTICE_LENGTH: int = 2000
MAX_DOCUMENT_ID_LENGTH: int = 64
MAX_CITATIONS: int = 100
MIN_LIST_LIMIT: int = 1
MAX_LIST_LIMIT: int = 100
MAX_PROCEDURE_SLUG_LENGTH: int = 128  # must match MAX_SLUG_CHARS (core.procedures.models)

# Duplicates core.procedures.models.KEBAB_PATTERN on purpose: core.answers must
# not import core.procedures (no cross-module dependency, see the decision
# record). A unit test pins the two string literals equal.
_KEBAB_PATTERN = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")


class ProcedureRef(NamedTuple):
    """The procedure slug and revision a saved checklist came from."""

    slug: str
    revision: int


@dataclass(frozen=True)
class StoredAnswer:
    """An answer as stored for one user."""

    id: UUID
    user_id: str
    question: str
    result: Answer | NoReliableAnswer
    created_at: datetime
    procedure: ProcedureRef | None = None


class AnswerStoreError(Exception):
    """A store failure. Holds the operation and the SQLSTATE only, no data."""

    def __init__(self, operation: str, sqlstate: str | None = None) -> None:
        super().__init__(f"answer store failed: operation={operation} sqlstate={sqlstate}")
        self.operation = operation
        self.sqlstate = sqlstate


class AnswerStore(Protocol):
    """Repository port. The tenant comes from the tenant context."""

    def save(
        self,
        user_id: str,
        question: str,
        result: Answer | NoReliableAnswer,
        *,
        procedure: ProcedureRef | None = None,
    ) -> StoredAnswer:
        """Store the answer and its citations in one transaction.

        ``procedure`` is the slug and revision of the checklist the answer
        came from, or ``None`` for a refusal or an answer with no checklist.
        """
        ...

    def get(self, answer_id: UUID, user_id: str) -> StoredAnswer | None:
        """Return the answer of this user, or ``None``."""
        ...

    def list_for_user(self, user_id: str, limit: int = 20) -> list[StoredAnswer]:
        """Return answers of this user, newest first."""
        ...

    def delete(self, answer_id: UUID, user_id: str) -> bool:
        """Delete one answer of this user; ``False`` when the user has no such answer.

        When it was the last answer for its procedure, the ticks of that procedure go too.
        """
        ...

    def purge_expired(self, retention_days: int, batch: int) -> int:
        """Delete at most ``batch`` expired answers of all tenants."""
        ...


def _check_text(value: str | None, field: str, cap: int, *, required: bool = False) -> None:
    if value is None:
        return
    if required and not value.strip():
        raise ValueError(f"{field} must not be blank")
    if len(value) > cap:
        raise ValueError(f"{field} is longer than {cap} characters")


def _check_citation(citation: Citation) -> None:
    _check_text(citation.source_url, "source_url", MAX_URL_LENGTH, required=True)
    _check_text(citation.quote, "quote", MAX_QUOTE_LENGTH, required=True)
    _check_text(citation.law, "law", MAX_LABEL_LENGTH)
    _check_text(citation.article, "article", MAX_LABEL_LENGTH)
    _check_text(citation.paragraph, "paragraph", MAX_LABEL_LENGTH)
    _check_text(citation.document_id, "document_id", MAX_DOCUMENT_ID_LENGTH)
    _check_office(citation)


def _check_office(citation: Citation) -> None:
    """The note and its check date come together. No length cap: a procedure has none."""
    note = citation.verify_with_office
    if (note is None) != (citation.last_checked is None) or (note is not None and not note.strip()):
        raise ValueError("verify_with_office and last_checked must both be set or both be empty")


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


def _check_procedure(procedure: ProcedureRef, result: Answer | NoReliableAnswer) -> None:
    if isinstance(result, NoReliableAnswer):
        raise ValueError("a refusal must not carry a procedure")
    if len(procedure.slug) > MAX_PROCEDURE_SLUG_LENGTH or not _KEBAB_PATTERN.fullmatch(
        procedure.slug
    ):
        raise ValueError(f"procedure.slug is invalid or longer than {MAX_PROCEDURE_SLUG_LENGTH}")
    if procedure.revision < 1:
        raise ValueError("procedure.revision must be at least 1")


def validate_answer(
    question: str,
    result: Answer | NoReliableAnswer,
    *,
    procedure: ProcedureRef | None = None,
) -> None:
    """Raise ``ValueError`` for a blank or over-long text, a bad citation count,
    or a ``procedure`` that is invalid for ``result``.
    """
    _check_text(question, "question", MAX_QUESTION_LENGTH, required=True)
    _check_result(result)
    if procedure is not None:
        _check_procedure(procedure, result)


def validate_list_limit(limit: int) -> None:
    """Raise ``ValueError`` unless ``limit`` is 1 to 100."""
    _check_range(limit, "limit", MIN_LIST_LIMIT, MAX_LIST_LIMIT)

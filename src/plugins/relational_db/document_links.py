"""PostgreSQL store of the links between laws (ADR-0014, ADR-0019).

It serves background jobs and reads documents of all tenants, so a user request must
never reach it. ``LawDocument.tenant_id`` tells the caller who owns the data.
"""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import Engine, delete, insert, select
from sqlalchemy.orm import Session

from core.document_links import DocumentLink, LawDocument
from core.law_keys import is_law_key, law_of
from data.models import DocumentLinkRow, DocumentStatus, LegalDocument

__all__ = ["PostgresDocumentLinkStore"]

# Rows of one INSERT: keeps the statement far below the limit of 65,535 parameters.
_INSERT_ROWS = 1000
_ELI = LegalDocument.metadata_["eli"].astext


class PostgresDocumentLinkStore:
    """Reads approved laws and replaces their links."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def current_law_ids(self) -> list[str]:
        """Ids of the documents that stand for a law, in id order.

        Two approved documents of one tenant can be copies of one law. The newest one
        (``last_updated``, then ``id``) is the current one.
        """
        stmt = (
            select(LegalDocument.id, _ELI)
            .distinct(LegalDocument.tenant_id, _ELI)
            .where(LegalDocument.status == DocumentStatus.APPROVED.value, _ELI.is_not(None))
            .order_by(
                LegalDocument.tenant_id,
                _ELI,
                LegalDocument.last_updated.desc(),
                LegalDocument.id.desc(),
            )
        )
        with Session(self._engine) as session:
            return sorted(doc_id for doc_id, eli in session.execute(stmt) if is_law_key(eli))

    def read_law(self, document_id: str) -> LawDocument | None:
        """The document, or ``None`` when it is missing, not approved or has no ELI id."""
        stmt = select(
            LegalDocument.tenant_id, _ELI, LegalDocument.source_url, LegalDocument.content
        ).where(
            LegalDocument.id == document_id,
            LegalDocument.status == DocumentStatus.APPROVED.value,
        )
        with Session(self._engine) as session:
            row = session.execute(stmt).one_or_none()
        if row is None or not is_law_key(row[1]):
            return None
        return LawDocument(document_id, row[0], row[1], row[2], row[3])

    def replace_links(self, document_id: str, links: Sequence[DocumentLink]) -> bool:
        """Replace all links of a document in one transaction.

        Returns ``False``, and writes nothing, when the document is gone. The row lock
        makes a delete of the document wait, and makes two replaces run one by one.
        """
        rows = [
            {
                "document_id": document_id,
                "position": position,
                "source_key": link.source_key,
                "relationship": link.relationship,
                "target_key": link.target_key,
                "target_law": None if link.target_key is None else law_of(link.target_key),
                "reason": link.reason,
                "quote": link.quote,
            }
            for position, link in enumerate(links)
        ]
        lock = select(LegalDocument.id).where(LegalDocument.id == document_id).with_for_update()
        with Session(self._engine) as session, session.begin():
            if session.execute(lock).one_or_none() is None:
                return False
            session.execute(
                delete(DocumentLinkRow)
                .where(DocumentLinkRow.document_id == document_id)
                .execution_options(synchronize_session=False)
            )
            for start in range(0, len(rows), _INSERT_ROWS):
                session.execute(insert(DocumentLinkRow), rows[start : start + _INSERT_ROWS])
        return True

    def links_of(self, document_id: str) -> list[DocumentLink]:
        """The stored links of one document, in text order."""
        stmt = (
            select(DocumentLinkRow)
            .where(DocumentLinkRow.document_id == document_id)
            .order_by(DocumentLinkRow.position)
        )
        with Session(self._engine) as session:
            return [
                DocumentLink(r.source_key, r.relationship, r.target_key, r.reason, r.quote)
                for r in session.execute(stmt).scalars()
            ]

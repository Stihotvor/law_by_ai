"""PostgreSQL store of the titles of linked acts (ADR-0014).

It serves a background job that runs with no tenant, so it sees shared documents only: a
law that only a tenant document cites is never looked up outside.
"""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import Engine, exists, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from core.document_links import ActTitle
from core.security import tenant_context
from data.models import ActTitleRow, DocumentLinkRow, DocumentStatus, LegalDocument

__all__ = ["PostgresActTitleStore"]

# A failed lookup is tried again after this time: the Sejm can add an act later.
_RETRY_AFTER = timedelta(days=1)
_ELI = LegalDocument.metadata_["eli"].astext
_SHARED_APPROVED = (
    LegalDocument.tenant_id.is_(None),
    LegalDocument.status == DocumentStatus.APPROVED.value,
)


class PostgresActTitleStore:
    """Finds the linked acts with no title and saves what the Sejm says about them."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def missing(self, limit: int) -> list[str]:
        """Keys that shared documents link to, not loaded themselves and not yet known."""
        loaded = select(_ELI).where(*_SHARED_APPROVED, _ELI.is_not(None))
        known = exists().where(
            ActTitleRow.law_key == DocumentLinkRow.target_law,
            or_(
                ActTitleRow.title.is_not(None),
                ActTitleRow.checked_at > func.now() - _RETRY_AFTER,
            ),
        )
        statement = (
            select(DocumentLinkRow.target_law)
            .join(LegalDocument, LegalDocument.id == DocumentLinkRow.document_id)
            .where(
                *_SHARED_APPROVED,
                DocumentLinkRow.target_law.is_not(None),
                DocumentLinkRow.target_law.not_in(loaded),
                ~known,
            )
            # A random order: an act that the Sejm fails on stops its run, and must not
            # stand before the others in every run.
            .group_by(DocumentLinkRow.target_law)
            .order_by(func.random())
            .limit(limit)
        )
        with tenant_context(None), Session(self._engine) as session:
            return [key for key in session.execute(statement).scalars() if key is not None]

    def save(self, act: ActTitle) -> None:
        """Insert or replace one act."""
        values = {"title": act.title, "text_html": act.text_html, "text_pdf": act.text_pdf}
        statement = insert(ActTitleRow).values(law_key=act.law_key, **values)
        with Session(self._engine) as session, session.begin():
            session.execute(
                statement.on_conflict_do_update(
                    index_elements=[ActTitleRow.law_key],
                    set_={**values, "checked_at": func.now()},
                )
            )

"""PostgreSQL store of the links between laws (ADR-0014, ADR-0019).

It serves background jobs and works on documents of all tenants, so a user request must
never reach it. Row level security stays on: database functions tell the ids, the
tenants and the link keys, and every read of text and every write runs as the tenant of the
document. The engine needs :func:`plugins.relational_db.postgres.apply_tenant_rls`.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace

from sqlalchemy import (
    ColumnElement,
    Engine,
    ScalarSelect,
    delete,
    func,
    insert,
    or_,
    select,
    text,
)
from sqlalchemy.orm import Session, aliased

from core.document_links import (
    DocumentLink,
    IncomingLink,
    LawDocument,
    LinkQueue,
    RelatedLaw,
    RelatedLaws,
)
from core.law_keys import is_law_key, law_of
from core.security import tenant_context
from core.security.tenant import get_current_tenant
from data.models import (
    ActTitleRow,
    DocumentLinkRow,
    DocumentStatus,
    GraphSyncRow,
    LawVersionRow,
    LegalDocument,
)

__all__ = ["PostgresDocumentLinkStore", "PostgresLawLinkReader"]

# Rows of one INSERT: keeps the statement far below the limit of 65,535 parameters.
_INSERT_ROWS = 1000
# SECURITY DEFINER functions: ids, tenants and link keys only, no text.
_CURRENT_LAWS = text("SELECT id, eli FROM public.current_law_ids()")
_LAW_TENANT = text("SELECT tenant_id FROM public.law_document_tenant(:id)")
_COPIES = text("SELECT public.law_copy_ids(:tenant, :law)")
_LINKS_INTO = text(
    "SELECT tenant_id, document_id, source_key, relationship, target_key "
    "FROM public.links_into_law(:law, :tenant)"
)
_ELI = LegalDocument.metadata_["eli"].astext
# The law of the article that a link starts in. A link with another law than the ELI id of
# its document is from an older text.
_SOURCE_LAW = func.split_part(DocumentLinkRow.source_key, "#", 1)
_APPROVED = LegalDocument.status == DocumentStatus.APPROVED.value


class PostgresDocumentLinkStore:
    """Reads approved laws and replaces their links."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def current_law_ids(self) -> list[str]:
        """Ids of the documents that stand for a law, of all tenants, in id order.

        Two approved documents of one tenant can be copies of one law. The newest one
        (``last_updated``, then ``id``) is the current one.
        """
        with Session(self._engine) as session:
            rows = session.execute(_CURRENT_LAWS)
            return sorted(doc_id for doc_id, eli in rows if is_law_key(eli))

    def read_law(self, document_id: str) -> LawDocument | None:
        """The document, or ``None`` when it is missing, not approved or has no ELI id."""
        with Session(self._engine) as session:
            owner = session.execute(_LAW_TENANT, {"id": document_id}).one_or_none()
        if owner is None:
            return None
        return self._read(owner[0], document_id)

    def _read(self, tenant_id: str | None, document_id: str) -> LawDocument | None:
        """Read an approved law as its tenant."""
        stmt = select(_ELI, LegalDocument.source_url, LegalDocument.content).where(
            LegalDocument.id == document_id,
            LegalDocument.status == DocumentStatus.APPROVED.value,
        )
        with tenant_context(tenant_id), Session(self._engine) as session:
            row = session.execute(stmt).one_or_none()
        if row is None or not is_law_key(row[0]):
            return None
        return LawDocument(document_id, tenant_id, row[0], row[1], row[2])

    def current_law(self, tenant_id: str | None, law_key: str) -> LawDocument | None:
        """The newest approved copy of a law in one tenant (``None`` is shared), if any."""
        with Session(self._engine) as session:
            ids = session.execute(_COPIES, {"tenant": tenant_id, "law": law_key}).scalars().all()
        return self._read(tenant_id, ids[0]) if ids else None

    def clear_other_links(self, law: LawDocument) -> None:
        """Delete the links of the other copies of *law*, so that only one copy has links."""
        params = {"tenant": law.tenant_id, "law": law.law_key}
        with (
            tenant_context(law.tenant_id),
            Session(self._engine) as session,
            session.begin(),
        ):
            ids = session.execute(_COPIES, params).scalars().all()
            session.execute(
                delete(DocumentLinkRow)
                .where(DocumentLinkRow.document_id.in_([i for i in ids if i != law.id]))
                .execution_options(synchronize_session=False)
            )

    def links_into(self, tenant_id: str | None, law_key: str) -> list[IncomingLink]:
        """Links to a law or its articles, of approved laws.

        A shared law can be the target of every tenant. A law of a tenant can be the target
        of the documents of this tenant only.
        """
        with Session(self._engine) as session:
            rows = session.execute(_LINKS_INTO, {"tenant": tenant_id, "law": law_key})
            return [IncomingLink(*row) for row in rows]

    def replace_links(self, law: LawDocument, links: Sequence[DocumentLink]) -> bool:
        """Replace all links of a document, as its tenant, in one transaction.

        Returns ``False``, and writes nothing, when the document is gone. The row lock
        makes a delete of the document wait, and makes two replaces run one by one.
        """
        rows = [
            {
                "document_id": law.id,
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
        lock = select(LegalDocument.id).where(LegalDocument.id == law.id).with_for_update()
        with (
            tenant_context(law.tenant_id),
            Session(self._engine) as session,
            session.begin(),
        ):
            if session.execute(lock).one_or_none() is None:
                return False
            session.execute(
                delete(DocumentLinkRow)
                .where(DocumentLinkRow.document_id == law.id)
                .execution_options(synchronize_session=False)
            )
            for start in range(0, len(rows), _INSERT_ROWS):
                session.execute(insert(DocumentLinkRow), rows[start : start + _INSERT_ROWS])
        return True

    def links_of(self, document_id: str) -> list[DocumentLink]:
        """The stored links of a document that the current tenant can read, in text order."""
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


class PostgresLawLinkReader:
    """The related laws of a document, for a user request.

    It reads as the tenant of the context only: own and shared rows, by the filter here and
    by row level security.
    """

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def related(self, document_id: str) -> RelatedLaws | None:
        """``None`` when the document is not readable, not approved or not a law."""
        tenant = get_current_tenant() or None
        readable: ColumnElement[bool] = LegalDocument.tenant_id.is_(None)
        if tenant is not None:
            readable = or_(LegalDocument.tenant_id == tenant, readable)
        with tenant_context(tenant), Session(self._engine) as session:
            opened = session.execute(
                select(_ELI, LegalDocument.tenant_id).where(
                    LegalDocument.id == document_id, _APPROVED, readable
                )
            ).one_or_none()
            if opened is None or not is_law_key(opened[0]):
                return None
            law: str = opened[0]
            current = _current_copy(law, opened[1])
            return RelatedLaws(
                self._outgoing(session, law, current, readable),
                self._incoming(session, law, readable),
                _queue(session, readable, GraphSyncRow.document_id.in_([document_id, current])),
                _queue(session, readable),
            )

    def _outgoing(
        self,
        session: Session,
        law: str,
        current: ScalarSelect[str],
        readable: ColumnElement[bool],
    ) -> tuple[RelatedLaw, ...]:
        rows = session.execute(
            select(DocumentLinkRow.target_law, DocumentLinkRow.relationship)
            .where(
                DocumentLinkRow.document_id == current,
                DocumentLinkRow.target_law != law,
                _SOURCE_LAW == law,  # noqa: SIM300
            )
            .distinct()
        )
        links: dict[str, set[str]] = {}
        for target, relationship in rows:
            if target is not None:  # "!=" above leaves out NULL, the type does not know
                links.setdefault(target, set()).add(relationship)
        return _outside(session, _related(links, self._copies(session, list(links), readable)))

    def _incoming(
        self, session: Session, law: str, readable: ColumnElement[bool]
    ) -> tuple[RelatedLaw, ...]:
        rows = session.execute(
            select(_ELI, DocumentLinkRow.document_id, DocumentLinkRow.relationship)
            .join(LegalDocument, LegalDocument.id == DocumentLinkRow.document_id)
            .where(
                DocumentLinkRow.target_law == law,
                _SOURCE_LAW == _ELI,
                _ELI != law,  # noqa: SIM300
                _APPROVED,
                readable,
            )
            .distinct()
        ).all()
        copies = self._copies(session, list({row[0] for row in rows}), readable)
        links: dict[str, set[str]] = {}
        for source, document_id, relationship in rows:
            # A link of another copy than the shown one does not count.
            if source in copies and copies[source][0] == document_id:
                links.setdefault(source, set()).add(relationship)
        return _related(links, copies)

    def _copies(
        self, session: Session, laws: list[str], readable: ColumnElement[bool]
    ) -> dict[str, tuple[str, str]]:
        """Id and title of the copy to show of each loaded law: own first, then the newest."""
        if not laws:
            return {}
        rows = session.execute(
            select(_ELI, LegalDocument.id, LegalDocument.title)
            .where(_ELI.in_(laws), _APPROVED, readable)
            .order_by(
                LegalDocument.tenant_id.is_(None),
                LegalDocument.last_updated.desc(),
                LegalDocument.id.desc(),
            )
        )
        copies: dict[str, tuple[str, str]] = {}
        for law, document_id, title in rows:
            copies.setdefault(law, (document_id, title))
        return copies


def _current_copy(law: str, owner: str | None) -> ScalarSelect[str]:
    """The document that keeps the links of a law: the newest approved copy of a tenant."""
    return (
        select(LegalDocument.id)
        .where(_ELI == law, LegalDocument.tenant_id.is_not_distinct_from(owner), _APPROVED)  # noqa: SIM300
        .order_by(LegalDocument.last_updated.desc(), LegalDocument.id.desc())
        .limit(1)
        .scalar_subquery()
    )


def _queue(
    session: Session, readable: ColumnElement[bool], *only: ColumnElement[bool]
) -> LinkQueue | None:
    """The state of the queued laws that the reader can see; ``None`` with none queued."""
    errors = session.execute(
        select(GraphSyncRow.last_error)
        .join(LegalDocument, LegalDocument.id == GraphSyncRow.document_id)
        .where(_APPROVED, _ELI.is_not(None), readable, *only)
        .order_by(GraphSyncRow.last_error.is_not(None))
        .limit(1)
    ).all()
    if not errors:
        return None
    return LinkQueue.WAITING if errors[0][0] is None else LinkQueue.FAILED


def _outside(session: Session, laws: tuple[RelatedLaw, ...]) -> tuple[RelatedLaw, ...]:
    """Fill in what is known of the laws that are not in Documents.

    The title of the article wordings comes first, then the one the Sejm gave.
    """
    keys = [law.law_key for law in laws if law.document_id is None]
    if not keys:
        return laws
    # The title of the newest build, as Law on a date shows it.
    build = aliased(LawVersionRow)
    newest = (
        select(func.max(build.recorded_at))
        .where(build.law_key == LawVersionRow.law_key)
        .scalar_subquery()
    )
    dated: dict[str, str] = {  # noqa: C416
        key: title
        for key, title in session.execute(
            select(LawVersionRow.law_key, func.max(LawVersionRow.law_title))
            .where(LawVersionRow.law_key.in_(keys), LawVersionRow.recorded_at == newest)
            .group_by(LawVersionRow.law_key)
        )
    }
    acts = {
        act.law_key: act
        for act in session.execute(
            select(ActTitleRow).where(ActTitleRow.law_key.in_(keys))
        ).scalars()
    }

    def fill(law: RelatedLaw) -> RelatedLaw:
        if law.document_id is not None:
            return law
        act = acts.get(law.law_key)
        return replace(
            law,
            title=dated.get(law.law_key) or (act.title if act else None),
            text_html=bool(act and act.text_html),
            text_pdf=bool(act and act.text_pdf),
            dated=law.law_key in dated,
        )

    found = [fill(law) for law in laws]
    return tuple(
        sorted(
            found,
            key=lambda r: (r.document_id is None, r.title is None, r.title or "", r.law_key),
        )
    )


def _related(
    links: dict[str, set[str]], copies: dict[str, tuple[str, str]]
) -> tuple[RelatedLaw, ...]:
    """Loaded laws first, by title, then the others by key."""
    found = [
        RelatedLaw(law, tuple(sorted(kinds)), *copies.get(law, (None, None)))
        for law, kinds in links.items()
    ]
    return tuple(sorted(found, key=lambda r: (r.title is None, r.title or "", r.law_key)))

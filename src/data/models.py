"""Shared ORM models (issue #16).

Holds the SQLAlchemy declarative ``Base``, the ``LegalDocument`` model, its
``LegalDocumentDuplicate`` archive, the ``RejectedDocument`` audit model (issue
#92), the ``Chunk`` table and the procedure knowledge base tables ``Procedure``,
``ProcedureStep`` and ``ProcedureRevision``, and ``LawVersionRow``.
``Base`` is shared with the user/tenant models in
``plugins.relational_db.postgres``, so all tables live on one
``Base.metadata`` that Alembic autogenerates against (``migrations/env.py``).
"""

from __future__ import annotations

from datetime import date, datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    ForeignKey,
    Identity,
    Index,
    Integer,
    PrimaryKeyConstraint,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, TIMESTAMP, TSVECTOR
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, validates
from sqlalchemy.sql.elements import conv

from core.content_hash import content_hash
from core.source_url import normalize_source_url


class DocumentStatus(StrEnum):
    """Review state of a document (issue #92).

    Review state is global (one admin control for every tenant). A rejected
    document is deleted, so there is no ``rejected`` value; the reject is
    recorded in ``rejected_document``.
    """

    NEEDS_REVIEW = "needs_review"
    APPROVED = "approved"


class LegalArea(StrEnum):
    """Area of law of a document (charter areas). An admin sets it at approve."""

    FAMILY = "family"
    CHILD_CARE = "child_care"
    TAXES = "taxes"
    ANTI_DISCRIMINATION = "anti_discrimination"


_STATUS_SQL_VALUES = ", ".join(f"'{s.value}'" for s in DocumentStatus)
_AREA_SQL_VALUES = ", ".join(f"'{a.value}'" for a in LegalArea)


class Base(DeclarativeBase):
    pass


class LegalDocument(Base):
    """Legal document model: one row per tenant and normalized source URL.

    Assigning ``source_url`` also sets ``source_url_norm``, and assigning ``content``
    also sets ``content_hash``, so no writer can set one without the other. A row
    with an empty URL is outside the unique index.
    """

    __tablename__ = "legal_document"
    __table_args__ = (
        CheckConstraint(
            f"status IN ({_STATUS_SQL_VALUES})",
            name=conv("ck_legal_document_status"),
        ),
        CheckConstraint(f"area IN ({_AREA_SQL_VALUES})", name=conv("ck_legal_document_area")),
        Index("ix_legal_document_search_vector", "search_vector", postgresql_using="gin"),
        # Two shared rows (NULL tenant) with one URL are duplicates too. The key is a hash,
        # because a long non-Latin URL does not fit in a B-tree entry (about 2,700 bytes).
        Index(
            "uq_legal_document_source_url_norm_tenant",
            text("md5(source_url_norm)"),
            "tenant_id",
            unique=True,
            postgresql_nulls_not_distinct=True,
            postgresql_where=text("source_url_norm <> ''"),
        ),
        # Finds the approved copies of one law by its ELI id.
        Index(
            "ix_legal_document_eli",
            text("(metadata ->> 'eli')"),
            postgresql_where=text("status = 'approved'"),
        ),
        Index(
            "ix_legal_document_tenant_status_updated",
            "tenant_id",
            "status",
            text("last_updated DESC"),
            text("id DESC"),
        ),
        Index("ix_legal_document_tenant_source", "tenant_id", "source"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    title: Mapped[str] = mapped_column(String(512))
    content: Mapped[str] = mapped_column(String())
    source: Mapped[str] = mapped_column(String(256))
    source_url: Mapped[str] = mapped_column(String(1024))
    source_url_norm: Mapped[str] = mapped_column(String(1024))
    last_updated: Mapped[datetime] = mapped_column(TIMESTAMP(timezone=True))
    metadata_: Mapped[dict[str, Any] | None] = mapped_column(JSONB, name="metadata")
    is_processed: Mapped[bool]
    tenant_id: Mapped[str | None] = mapped_column(String(64), default=None)
    status: Mapped[str] = mapped_column(
        String(32),
        default=DocumentStatus.NEEDS_REVIEW.value,
        server_default=DocumentStatus.NEEDS_REVIEW.value,
    )
    # Hash of ``content`` (``core.content_hash``). NULL (a row written with plain SQL) means
    # unknown: the next fetch then counts as a change.
    content_hash: Mapped[str | None] = mapped_column(String(64))
    # Facets. All are optional; the source gives doc_type in its own words ("Ustawa").
    doc_type: Mapped[str | None] = mapped_column(String(128))
    jurisdiction: Mapped[str | None] = mapped_column(String(16))
    area: Mapped[str | None] = mapped_column(String(32))
    # Base forms of title and content, written by the store; reads do not load it.
    search_vector: Mapped[Any] = mapped_column(TSVECTOR, nullable=True, deferred=True)

    @validates("source_url")
    def _set_source_url_norm(self, _key: str, value: object) -> object:
        # A value that is not a string is left to the database constraint.
        if isinstance(value, str):
            self.source_url_norm = normalize_source_url(value)
        return value

    @validates("content")
    def _set_content_hash(self, _key: str, value: object) -> object:
        if isinstance(value, str):
            self.content_hash = content_hash(value)
        return value


class LegalDocumentDuplicate(Base):
    """Archive of the duplicate rows that revision ``d3f18a7c4b20`` removed.

    A full copy of each removed ``legal_document`` row, the id of the row that was
    kept and the time. No app code reads it and ``lawbyai_app`` has no grant on it.
    """

    __tablename__ = "legal_document_duplicate"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    title: Mapped[str] = mapped_column(String(512))
    content: Mapped[str] = mapped_column(String())
    source: Mapped[str] = mapped_column(String(256))
    source_url: Mapped[str] = mapped_column(String(1024))
    last_updated: Mapped[datetime] = mapped_column(TIMESTAMP(timezone=True))
    metadata_: Mapped[dict[str, Any] | None] = mapped_column(JSONB, name="metadata")
    is_processed: Mapped[bool]
    tenant_id: Mapped[str | None] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(32))
    doc_type: Mapped[str | None] = mapped_column(String(128))
    jurisdiction: Mapped[str | None] = mapped_column(String(16))
    area: Mapped[str | None] = mapped_column(String(32))
    search_vector: Mapped[Any] = mapped_column(TSVECTOR, nullable=True)
    kept_document_id: Mapped[str] = mapped_column(String(64))
    archived_at: Mapped[datetime] = mapped_column(TIMESTAMP(timezone=True))


class Chunk(Base):
    """One slice of a document text, made by the document processor.

    A chunk belongs to its document: the foreign key removes the chunks when the
    document row is deleted. There is no ``tenant_id``, so a reader must join
    ``legal_document`` and apply its tenant rule. ``search_vector`` holds the base
    forms of ``text``; search uses it to pick the best quote of a document.
    """

    __tablename__ = "chunk"
    __table_args__ = (
        PrimaryKeyConstraint("document_id", "position", name=conv("pk_chunk")),
        CheckConstraint("position >= 0", name=conv("ck_chunk_position")),
        CheckConstraint(
            "start_offset >= 0 AND end_offset - start_offset = char_length(text) "
            "AND end_offset > start_offset",
            name=conv("ck_chunk_offsets"),
        ),
    )

    document_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("legal_document.id", name=conv("fk_chunk_document_id"), ondelete="CASCADE"),
    )
    position: Mapped[int] = mapped_column(Integer)
    start_offset: Mapped[int] = mapped_column(Integer)
    end_offset: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    source_url: Mapped[str] = mapped_column(String(1024))
    area: Mapped[str | None] = mapped_column(Text)
    jurisdiction: Mapped[str | None] = mapped_column(Text)
    doc_type: Mapped[str | None] = mapped_column(Text)
    doc_date: Mapped[date | None] = mapped_column(Date)
    search_vector: Mapped[Any] = mapped_column(TSVECTOR, deferred=True)


class LegalDocumentVersion(Base):
    """One version of a document (ADR-0007). The text is the commit ``commit_id`` in Git.

    Append-only: ``lawbyai_app`` has SELECT and INSERT. The rows go when the document goes.
    There is no ``tenant_id``: row level security gives a version the rule of its document.
    """

    __tablename__ = "document_version"
    __table_args__ = (
        UniqueConstraint("document_id", "number", name=conv("uq_document_version_number")),
        CheckConstraint("number >= 1", name=conv("ck_document_version_number_min")),
        CheckConstraint("content_hash ~ '^[0-9a-f]{64}$'", name=conv("ck_document_version_hash")),
        CheckConstraint(
            "commit_id ~ '^([0-9a-f]{40}|[0-9a-f]{64})$'", name=conv("ck_document_version_commit")
        ),
        Index("ix_document_version_created_at", "created_at", "id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    document_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey(
            "legal_document.id", ondelete="CASCADE", name=conv("fk_document_version_document")
        ),
    )
    number: Mapped[int] = mapped_column(Integer)
    content_hash: Mapped[str] = mapped_column(String(64))
    commit_id: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(TIMESTAMP(timezone=True))


class RejectedDocument(Base):
    """Audit row for a rejected (deleted) document (issue #92).

    No foreign key to ``legal_document``: the document row is deleted on reject.
    No ``tenant_id``: review state is global. ``source_url`` keeps the raw URL.
    ``source_url_norm`` is the normalized URL (``core.source_url``); it is indexed
    for :meth:`PostgreSQLStore.is_rejected`. The URL indexes are hash indexes: a long
    non-Latin URL does not fit in a B-tree entry.
    """

    __tablename__ = "rejected_document"
    __table_args__ = (
        Index("ix_rejected_document_source_url", "source_url", postgresql_using="hash"),
        Index("ix_rejected_document_source_url_norm", "source_url_norm", postgresql_using="hash"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    document_id: Mapped[str] = mapped_column(String(64))
    source_url: Mapped[str] = mapped_column(String(1024))
    source_url_norm: Mapped[str] = mapped_column(String(1024))
    admin: Mapped[str] = mapped_column(String(256))
    rejected_at: Mapped[datetime] = mapped_column(TIMESTAMP(timezone=True))


class DocumentLinkRow(Base):
    """One link, or one unresolved reference, found in the text of a document.

    Derived data: the extraction writes it again from ``legal_document.content``. The
    rows go with their document (cascade). There is no ``tenant_id``: row level security
    gives a link the rule of its document. ``lawbyai_app`` cannot update a row.
    """

    __tablename__ = "document_link"
    __table_args__ = (
        PrimaryKeyConstraint("document_id", "position", name=conv("pk_document_link")),
        CheckConstraint(
            "relationship IN ('CITES', 'AMENDS', 'REPEALS')",
            name=conv("ck_document_link_relationship"),
        ),
        CheckConstraint(
            "(target_key IS NULL) = (reason IS NOT NULL)", name=conv("ck_document_link_target")
        ),
        CheckConstraint(
            "(target_key IS NULL) = (target_law IS NULL)", name=conv("ck_document_link_law")
        ),
        Index("ix_document_link_target_law", "target_law"),
    )

    document_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey(
            "legal_document.id", name=conv("fk_document_link_document_id"), ondelete="CASCADE"
        ),
    )
    position: Mapped[int] = mapped_column(Integer)
    source_key: Mapped[str] = mapped_column(String(64))
    relationship: Mapped[str] = mapped_column(String(16))
    target_key: Mapped[str | None] = mapped_column(String(64))
    # Law part of target_key: finds every link into a law and its articles.
    target_law: Mapped[str | None] = mapped_column(String(32))
    reason: Mapped[str | None] = mapped_column(String(32))
    quote: Mapped[str] = mapped_column(String(300))


class LawVersionRow(Base):
    """One wording of an article of shared public law (ADR-0020).

    No ``tenant_id`` and no row level security. Rows are only added: ``lawbyai_app`` has
    no UPDATE and no DELETE. The rows of one ``recorded_at`` are one build of a law.
    """

    __tablename__ = "law_version"
    __table_args__ = (
        PrimaryKeyConstraint(
            "law_key", "recorded_at", "article", "position", name=conv("pk_law_version")
        ),
        CheckConstraint("position >= 0", name=conv("ck_law_version_position")),
        CheckConstraint("valid_to > valid_from", name=conv("ck_law_version_interval")),
        CheckConstraint(
            "status IN ('verified', 'unverified', 'review')", name=conv("ck_law_version_status")
        ),
        CheckConstraint(
            "start_basis IN ('unknown', 'parsed', 'checked')",
            name=conv("ck_law_version_start_basis"),
        ),
    )

    law_key: Mapped[str] = mapped_column(String(32))
    recorded_at: Mapped[datetime] = mapped_column(TIMESTAMP(timezone=True))
    article: Mapped[str] = mapped_column(String(16))
    position: Mapped[int] = mapped_column(Integer)
    valid_from: Mapped[date] = mapped_column(Date)
    valid_to: Mapped[date | None] = mapped_column(Date)
    known_until: Mapped[date] = mapped_column(Date)
    content: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16))
    source: Mapped[str] = mapped_column(Text)
    start_basis: Mapped[str] = mapped_column(String(16))
    law_title: Mapped[str] = mapped_column(Text, server_default="")
    location: Mapped[str] = mapped_column(Text, server_default="")
    printed_in: Mapped[str] = mapped_column(String(32), server_default="")
    doubt: Mapped[str] = mapped_column(Text, server_default="")
    # Base forms of the location (weight A) and the text (weight D); NULL with no text.
    search_vector: Mapped[Any] = mapped_column(TSVECTOR, nullable=True, deferred=True)


class ActTitleRow(Base):
    """Title and official files of a linked act, from the Sejm ELI API.

    Public data: no ``tenant_id`` and no row level security. ``title`` is NULL when the
    Sejm has no such act; the lookup is then tried again after a day.
    """

    __tablename__ = "act_title"
    __table_args__ = (
        PrimaryKeyConstraint("law_key", name=conv("pk_act_title")),
        # The rule of core.law_keys.
        CheckConstraint(
            "law_key ~ '^[A-Z]{2,10}/[0-9]{4}/[0-9]{1,6}$'", name=conv("ck_act_title_law_key")
        ),
    )

    # As wide as document_link.target_law.
    law_key: Mapped[str] = mapped_column(String(32))
    title: Mapped[str | None] = mapped_column(Text)
    text_html: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    text_pdf: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    checked_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), server_default=text("now()")
    )


class SourceFileRow(Base):
    """One file received from an official source, kept in the file store.

    Public data: no ``tenant_id`` and no row level security. Rows are only added; the
    newest of an address is the current one.
    """

    __tablename__ = "source_file"
    __table_args__ = (
        PrimaryKeyConstraint("address", "received_at", name=conv("pk_source_file")),
        CheckConstraint("sha256 ~ '^[0-9a-f]{64}$'", name=conv("ck_source_file_sha256")),
        CheckConstraint("size >= 0", name=conv("ck_source_file_size")),
    )

    address: Mapped[str] = mapped_column(String(256))
    received_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), server_default=text("clock_timestamp()")
    )
    sha256: Mapped[str] = mapped_column(String(64))
    size: Mapped[int] = mapped_column(BigInteger)
    changed: Mapped[str] = mapped_column(String(32), server_default="")


class GraphSyncRow(Base):
    """A document whose graph data is out of date (queue of the graph sync).

    A trigger on ``legal_document`` writes it. There is no foreign key: the row must
    outlive a deleted document. ``version`` grows with each change of the document.
    """

    __tablename__ = "graph_sync"
    __table_args__ = (PrimaryKeyConstraint("document_id", name=conv("pk_graph_sync")),)

    document_id: Mapped[str] = mapped_column(String(64))
    version: Mapped[int] = mapped_column(BigInteger, server_default=text("1"))
    queued_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), server_default=text("now()")
    )
    attempts: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    last_attempt_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))
    last_error: Mapped[str | None] = mapped_column(String(128))


class DocumentReviewAudit(Base):
    """Append-only row for each approve and reject (who, what, when).

    No foreign key: a rejected document is deleted. ``tenant_id`` is the tenant of the
    document (NULL for a shared one) and drives row level security. The database
    functions ``approve_document`` and ``reject_document`` write the rows;
    ``lawbyai_app`` has SELECT only.
    """

    __tablename__ = "document_review_audit"
    __table_args__ = (
        CheckConstraint(
            "action IN ('approve', 'reject')", name=conv("ck_document_review_audit_action")
        ),
        CheckConstraint("btrim(actor) <> ''", name=conv("ck_document_review_audit_actor")),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    document_id: Mapped[str] = mapped_column(String(64))
    tenant_id: Mapped[str | None] = mapped_column(String(64))
    action: Mapped[str] = mapped_column(String(16))
    actor: Mapped[str] = mapped_column(String(256))
    at: Mapped[datetime] = mapped_column(TIMESTAMP(timezone=True), server_default=text("now()"))


_KEBAB = "'^[a-z0-9]+(-[a-z0-9]+)*$'"
# A CHECK cannot use a subquery, so the items are joined with the control character 0x1f
# (pydantic refuses it in an alias) and the text is searched for a blank or NULL item.
_ALIASES_NOT_BLANK = (
    "cardinality(aliases) = 0 OR "
    r"array_to_string(aliases, E'\x1f', '') !~ E'(^|\x1f)\\s*(\x1f|$)'"
)


class Procedure(Base):
    """A procedure: shared reference data, no ``tenant_id`` and no RLS.

    ``lawbyai_app`` has SELECT, INSERT and UPDATE; no import deletes a procedure.
    The row and its steps hold the newest approved revision. ``revision`` is NULL
    while the procedure has drafts only.
    """

    __tablename__ = "procedure"
    __table_args__ = (
        UniqueConstraint("slug", name=conv("uq_procedure_slug")),
        CheckConstraint(f"slug ~ {_KEBAB}", name=conv("ck_procedure_slug")),
        CheckConstraint("btrim(title) <> ''", name=conv("ck_procedure_title")),
        CheckConstraint("revision >= 1", name=conv("ck_procedure_revision_min")),
        CheckConstraint("schema_version >= 1", name=conv("ck_procedure_schema_version_min")),
        CheckConstraint("cardinality(aliases) <= 50", name=conv("ck_procedure_aliases_max")),
        CheckConstraint(_ALIASES_NOT_BLANK, name=conv("ck_procedure_aliases_not_blank")),
        CheckConstraint(
            "jsonb_typeof(translations) = 'object'", name=conv("ck_procedure_translations")
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    slug: Mapped[str] = mapped_column(Text)
    title: Mapped[str] = mapped_column(Text)
    aliases: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default=text("'{}'"))
    schema_version: Mapped[int] = mapped_column(Integer)
    revision: Mapped[int | None] = mapped_column(Integer)
    updated_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), server_default=text("now()")
    )
    translations: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'"))


class ProcedureStep(Base):
    """One step of a procedure. Steps are replaced on import; history is in revisions."""

    __tablename__ = "procedure_step"
    __table_args__ = (
        PrimaryKeyConstraint("procedure_id", "position", name=conv("pk_procedure_step")),
        UniqueConstraint("procedure_id", "key", name=conv("uq_procedure_step_procedure_id_key")),
        CheckConstraint("position >= 0", name=conv("ck_procedure_step_position")),
        CheckConstraint(f"key ~ {_KEBAB}", name=conv("ck_procedure_step_key")),
        CheckConstraint("btrim(text) <> ''", name=conv("ck_procedure_step_text")),
        CheckConstraint(
            "btrim(verify_with_office) <> ''", name=conv("ck_procedure_step_verify_with_office")
        ),
        CheckConstraint("source_url LIKE 'https://%'", name=conv("ck_procedure_step_source_url")),
        CheckConstraint("btrim(text_pl) <> ''", name=conv("ck_procedure_step_text_pl")),
        CheckConstraint(
            "jsonb_typeof(translations) = 'object'", name=conv("ck_procedure_step_translations")
        ),
    )

    procedure_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("procedure.id", name=conv("fk_procedure_step_procedure_id"), ondelete="CASCADE"),
    )
    position: Mapped[int] = mapped_column(Integer)
    key: Mapped[str] = mapped_column(Text)
    text: Mapped[str] = mapped_column(Text)
    source_url: Mapped[str] = mapped_column(Text)
    last_checked: Mapped[date] = mapped_column(Date)
    verify_with_office: Mapped[str] = mapped_column(Text)
    text_pl: Mapped[str | None] = mapped_column(Text)
    # A plain string: the ``text`` column above hides the ``text`` function in this class.
    translations: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default="{}")


class ProcedureRevision(Base):
    """Append-only revision row; ``content`` is ``Procedure.model_dump(mode="json")``.

    ON DELETE RESTRICT: a cascade would bypass the append-only rule.
    ``lawbyai_app`` has SELECT and INSERT, and UPDATE on the three approval columns.
    A trigger refuses to change them once ``state`` is ``approved``. An approved row
    with no ``approved_by`` was live before approvals existed.
    """

    __tablename__ = "procedure_revision"
    __table_args__ = (
        UniqueConstraint(
            "procedure_id", "revision", name=conv("uq_procedure_revision_procedure_id_revision")
        ),
        CheckConstraint("revision >= 1", name=conv("ck_procedure_revision_revision_min")),
        CheckConstraint(
            "jsonb_typeof(content) = 'object'", name=conv("ck_procedure_revision_content")
        ),
        CheckConstraint("btrim(actor) <> ''", name=conv("ck_procedure_revision_actor")),
        CheckConstraint("state IN ('draft', 'approved')", name=conv("ck_procedure_revision_state")),
        CheckConstraint(
            "(approved_by IS NULL) = (approved_at IS NULL) "
            "AND (state = 'approved' OR approved_by IS NULL)",
            name=conv("ck_procedure_revision_approval"),
        ),
        CheckConstraint("btrim(approved_by) <> ''", name=conv("ck_procedure_revision_approved_by")),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    procedure_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey(
            "procedure.id", name=conv("fk_procedure_revision_procedure_id"), ondelete="RESTRICT"
        ),
    )
    revision: Mapped[int] = mapped_column(Integer)
    content: Mapped[dict[str, Any]] = mapped_column(JSONB)
    actor: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), server_default=text("now()")
    )
    state: Mapped[str] = mapped_column(Text, server_default="draft")
    approved_by: Mapped[str | None] = mapped_column(Text)
    approved_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))

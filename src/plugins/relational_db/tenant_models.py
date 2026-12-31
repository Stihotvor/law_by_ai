"""ORM models for the RLS-scoped ``tenants`` and ``users`` tables (ADR-0013)."""

from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import (
    TIMESTAMP,
    BigInteger,
    CheckConstraint,
    Date,
    Double,
    ForeignKeyConstraint,
    Identity,
    Index,
    Integer,
    PrimaryKeyConstraint,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql.elements import conv

from data.models import Base

__all__ = [
    "AdminActionAudit",
    "AnswerRow",
    "CitationRow",
    "FailedTaskRow",
    "ProgressRow",
    "Tenant",
    "User",
]


class Tenant(Base):
    """A tenant (workspace) row. ``id`` doubles as the tenant key everywhere."""

    __tablename__ = "tenants"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(256))


class User(Base):
    """A platform user row (ADR-0013). Email is unique across tenants."""

    __tablename__ = "users"
    # FK target for the composite user key of ``answer`` (migration ``e5a3c91d7b24``).
    __table_args__ = (UniqueConstraint("tenant_id", "id", name=conv("uq_users_tenant_id_id")),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    email: Mapped[str] = mapped_column(String(256), unique=True)
    password_hash: Mapped[str] = mapped_column(String(256))
    role: Mapped[str] = mapped_column(String(32))
    name: Mapped[str] = mapped_column(String(256), default="")
    is_active: Mapped[bool] = mapped_column(default=True)
    session_version: Mapped[int] = mapped_column(server_default=text("0"))


class AdminActionAudit(Base):
    """Append-only audit row of an admin user action (migration ``c4a91e7f2b58``).

    No foreign keys: a row outlives the users it names. ``lawbyai_app`` has only
    SELECT and INSERT. Row level security scopes reads and writes to the tenant.
    """

    __tablename__ = "admin_action_audit"
    __table_args__ = (
        Index("ix_admin_action_audit_tenant_id_created_at", "tenant_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64))
    actor_id: Mapped[str] = mapped_column(String(64))
    action: Mapped[str] = mapped_column(String(32))
    target_id: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), server_default=text("now()")
    )


class AnswerRow(Base):
    """A stored answer (migration ``e5a3c91d7b24``). Rows never change.

    Forced tenant RLS. ``lawbyai_app`` has SELECT, INSERT and DELETE; the
    retention purge runs in ``public.purge_expired_answers``.
    """

    __tablename__ = "answer"
    __table_args__ = (
        PrimaryKeyConstraint("id", name=conv("answer_pkey")),
        UniqueConstraint("tenant_id", "id", name=conv("uq_answer_tenant_id_id")),
        ForeignKeyConstraint(["tenant_id"], ["tenants.id"], name=conv("answer_tenant_fk")),
        ForeignKeyConstraint(
            ["tenant_id", "user_id"],
            ["users.tenant_id", "users.id"],
            name=conv("answer_user_fk"),
        ),
        CheckConstraint("kind IN ('answer', 'no_reliable_answer')", name=conv("ck_answer_kind")),
        CheckConstraint(
            "btrim(question) <> '' AND char_length(question) <= 4000",
            name=conv("ck_answer_question"),
        ),
        CheckConstraint(
            "btrim(notice) <> '' AND char_length(notice) <= 2000", name=conv("ck_answer_notice")
        ),
        CheckConstraint(
            "(kind = 'answer' AND confidence IS NOT NULL AND confidence BETWEEN 0 AND 1) "
            "OR (kind = 'no_reliable_answer' AND confidence IS NULL)",
            name=conv("ck_answer_confidence"),
        ),
        CheckConstraint(
            "(procedure_slug IS NULL AND procedure_revision IS NULL) "
            "OR (kind = 'answer' AND procedure_slug IS NOT NULL "
            "AND procedure_revision IS NOT NULL)",
            name=conv("ck_answer_procedure"),
        ),
        CheckConstraint(
            "procedure_slug ~ '^[a-z0-9]+(-[a-z0-9]+)*$'",
            name=conv("ck_answer_procedure_slug"),
        ),
        CheckConstraint(
            "procedure_revision >= 1",
            name=conv("ck_answer_procedure_revision"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, server_default=text("gen_random_uuid()"))
    tenant_id: Mapped[str] = mapped_column(String(64))
    user_id: Mapped[str] = mapped_column(String(64))
    question: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(String(32))
    confidence: Mapped[float | None] = mapped_column(Double)
    notice: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), server_default=text("now()")
    )
    procedure_slug: Mapped[str | None] = mapped_column(String(128))
    procedure_revision: Mapped[int | None] = mapped_column(Integer)


Index(
    "ix_answer_tenant_user_created",
    AnswerRow.tenant_id,
    AnswerRow.user_id,
    AnswerRow.created_at.desc(),
    AnswerRow.id.desc(),
)
Index("ix_answer_created_at", AnswerRow.created_at)


class CitationRow(Base):
    """One citation of a stored answer. No DELETE for ``lawbyai_app``: the FK cascades."""

    __tablename__ = "citation"
    __table_args__ = (
        PrimaryKeyConstraint("answer_id", "position", name=conv("citation_pkey")),
        ForeignKeyConstraint(
            ["tenant_id", "answer_id"],
            ["answer.tenant_id", "answer.id"],
            name=conv("citation_answer_fk"),
            ondelete="CASCADE",
        ),
        CheckConstraint("position BETWEEN 0 AND 99", name=conv("ck_citation_position")),
        CheckConstraint("btrim(source_url) <> ''", name=conv("ck_citation_source_url")),
        CheckConstraint(
            "btrim(quote) <> '' AND char_length(quote) <= 4000", name=conv("ck_citation_quote")
        ),
        CheckConstraint("char_length(law) <= 200", name=conv("ck_citation_law")),
        CheckConstraint("char_length(article) <= 200", name=conv("ck_citation_article")),
        CheckConstraint("char_length(paragraph) <= 200", name=conv("ck_citation_paragraph")),
        CheckConstraint("confidence BETWEEN 0 AND 1", name=conv("ck_citation_confidence")),
        CheckConstraint(
            "(verify_with_office IS NULL AND last_checked IS NULL) OR "
            "(verify_with_office IS NOT NULL AND last_checked IS NOT NULL "
            "AND btrim(verify_with_office) <> '')",
            name=conv("ck_citation_office"),
        ),
    )

    answer_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    tenant_id: Mapped[str] = mapped_column(String(64))
    position: Mapped[int] = mapped_column(SmallInteger)
    source_url: Mapped[str] = mapped_column(String(1024))
    quote: Mapped[str] = mapped_column(Text)
    confidence: Mapped[float] = mapped_column(Double)
    law: Mapped[str | None] = mapped_column(Text)
    article: Mapped[str | None] = mapped_column(Text)
    paragraph: Mapped[str | None] = mapped_column(Text)
    document_id: Mapped[str | None] = mapped_column(String(64))
    verify_with_office: Mapped[str | None] = mapped_column(Text)
    last_checked: Mapped[date | None] = mapped_column(Date)


class ProgressRow(Base):
    """One ticked step of a procedure (migration ``d4c8a1e97f36``). Rows never change.

    Forced tenant RLS. ``lawbyai_app`` has SELECT, INSERT and DELETE; the retention purge
    runs in ``public.purge_expired_progress``. No key to ``procedure_step``: an import
    replaces the steps, and the ticks must stay.
    """

    __tablename__ = "procedure_progress"
    __table_args__ = (
        PrimaryKeyConstraint(
            "tenant_id",
            "user_id",
            "procedure_id",
            "step_key",
            name=conv("procedure_progress_pkey"),
        ),
        ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"], name=conv("procedure_progress_tenant_fk")
        ),
        ForeignKeyConstraint(
            ["tenant_id", "user_id"],
            ["users.tenant_id", "users.id"],
            name=conv("procedure_progress_user_fk"),
        ),
        ForeignKeyConstraint(
            ["procedure_id"],
            ["procedure.id"],
            name=conv("procedure_progress_procedure_fk"),
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "step_key ~ '^[a-z0-9]+(-[a-z0-9]+)*$'",
            name=conv("ck_procedure_progress_step_key"),
        ),
        CheckConstraint("revision >= 1", name=conv("ck_procedure_progress_revision")),
        Index("ix_procedure_progress_confirmed_at", "confirmed_at"),
    )

    tenant_id: Mapped[str] = mapped_column(String(64))
    user_id: Mapped[str] = mapped_column(String(64))
    procedure_id: Mapped[int] = mapped_column(BigInteger)
    step_key: Mapped[str] = mapped_column(String(64))
    revision: Mapped[int] = mapped_column(Integer)
    confirmed_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), server_default=text("now()")
    )


class FailedTaskRow(Base):
    """A failed Celery task (migration ``b7d2e4f9a613``). Forced tenant RLS.

    ``lawbyai_app`` has SELECT, INSERT and UPDATE of ``state`` and ``retried_at``
    only; the retention purge runs in ``public.purge_failed_tasks``.
    """

    __tablename__ = "failed_tasks"
    __table_args__ = (
        PrimaryKeyConstraint("id", name=conv("failed_tasks_pkey")),
        UniqueConstraint("task_id", name=conv("uq_failed_tasks_task_id")),
        ForeignKeyConstraint(["tenant_id"], ["tenants.id"], name=conv("failed_tasks_tenant_fk")),
        CheckConstraint(
            "task_name IN ('fetch_document', 'index_document', 'fetch_web_page')",
            name=conv("ck_failed_tasks_task_name"),
        ),
        CheckConstraint(
            "jsonb_typeof(args) = 'object' AND octet_length(args::text) <= 4096",
            name=conv("ck_failed_tasks_args"),
        ),
        CheckConstraint(
            "error_class ~ '^[A-Za-z_][A-Za-z0-9_.]{0,127}$'",
            name=conv("ck_failed_tasks_error_class"),
        ),
        CheckConstraint(
            "reason_code IN ('retries_exhausted', 'permanent')",
            name=conv("ck_failed_tasks_reason_code"),
        ),
        CheckConstraint("state IN ('failed', 'requeued')", name=conv("ck_failed_tasks_state")),
        CheckConstraint(
            "(state = 'failed' AND retried_at IS NULL) "
            "OR (state = 'requeued' AND retried_at IS NOT NULL)",
            name=conv("ck_failed_tasks_retried"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, server_default=text("gen_random_uuid()"))
    task_id: Mapped[str] = mapped_column(String(64))
    task_name: Mapped[str] = mapped_column(String(64))
    tenant_id: Mapped[str] = mapped_column(String(64))
    args: Mapped[dict[str, str]] = mapped_column(JSONB)
    error_class: Mapped[str] = mapped_column(String(128))
    reason_code: Mapped[str] = mapped_column(String(32))
    state: Mapped[str] = mapped_column(String(16), server_default=text("'failed'"))
    created_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), server_default=text("now()")
    )
    retried_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))


Index(
    "ix_failed_tasks_tenant_created",
    FailedTaskRow.tenant_id,
    FailedTaskRow.created_at.desc(),
    FailedTaskRow.id.desc(),
)
Index("ix_failed_tasks_created_at", FailedTaskRow.created_at)

"""document_version: the versions of each document (ADR-0007)

One row per stored text of a document: the number, the hash, the Git commit that holds
the text and the time. ``lawbyai_app`` gets SELECT and INSERT only, so a version cannot
be changed. The rows go when the document row goes (``ON DELETE CASCADE``). Row level
security gives a version the rule of its document, as for ``chunk``.

The table starts empty. The first changed fetch of an old document records the text
that is stored now as version 1 and the new text as version 2.

The downgrade drops the table. The texts stay in the Git repository.

Revision ID: f28b6d0e1a42
Revises: e10a5c7d9f31
Create Date: 2026-12-24 23:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import TIMESTAMP

# revision identifiers, used by Alembic.
revision: str = "f28b6d0e1a42"
down_revision: str | Sequence[str] | None = "e10a5c7d9f31"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "document_version"
APP_ROLE = "lawbyai_app"
TENANT = "nullif(current_setting('app.current_tenant', true), '')"
# The same rules as the policies of legal_document (c9d4b72e15a8).
DOCUMENT = "SELECT 1 FROM public.legal_document d WHERE d.id = document_version.document_id"
READABLE = f"EXISTS ({DOCUMENT} AND (d.tenant_id IS NULL OR d.tenant_id = {TENANT}))"
WRITABLE = f"EXISTS ({DOCUMENT} AND d.tenant_id IS NOT DISTINCT FROM {TENANT})"
POLICIES = {
    "document_version_select": f"FOR SELECT USING ({READABLE})",
    "document_version_insert": f"FOR INSERT WITH CHECK ({WRITABLE})",
}


def upgrade() -> None:
    """Create the table, its index, the grants and the policies."""
    # The foreign key takes a short lock on legal_document.
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.create_table(
        TABLE,
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column(
            "document_id",
            sa.String(64),
            sa.ForeignKey(
                "legal_document.id", ondelete="CASCADE", name="fk_document_version_document"
            ),
            nullable=False,
        ),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("commit_id", sa.String(64), nullable=False),
        sa.Column("created_at", TIMESTAMP(timezone=True), nullable=False),
        sa.UniqueConstraint("document_id", "number", name="uq_document_version_number"),
        sa.CheckConstraint("number >= 1", name="ck_document_version_number_min"),
        sa.CheckConstraint("content_hash ~ '^[0-9a-f]{64}$'", name="ck_document_version_hash"),
        sa.CheckConstraint(
            "commit_id ~ '^([0-9a-f]{40}|[0-9a-f]{64})$'", name="ck_document_version_commit"
        ),
    )
    op.create_index("ix_document_version_created_at", TABLE, ["created_at", "id"])
    op.execute(f"GRANT SELECT, INSERT ON public.{TABLE} TO {APP_ROLE}")
    for name, rule in POLICIES.items():
        op.execute(f"CREATE POLICY {name} ON public.{TABLE} {rule}")
    op.execute(f"ALTER TABLE public.{TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE public.{TABLE} FORCE ROW LEVEL SECURITY")


def downgrade() -> None:
    """Drop the table. The commits stay in the Git repository."""
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.drop_table(TABLE)

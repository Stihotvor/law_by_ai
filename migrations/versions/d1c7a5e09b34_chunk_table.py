"""chunk: slices of a document text with offsets and metadata

The foreign key to ``legal_document`` has ``ON DELETE CASCADE``, so a deleted or
rejected document takes its chunks with it. ``lawbyai_app`` has SELECT, INSERT and
DELETE: chunks are replaced, never updated. The cascade needs no DELETE grant.

The downgrade drops the table. Chunks are derived data; the document processor makes
them again.

Revision ID: d1c7a5e09b34
Revises: e7b39c60d1f4
Create Date: 2026-12-24 18:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import TSVECTOR

# revision identifiers, used by Alembic.
revision: str = "d1c7a5e09b34"
down_revision: str | Sequence[str] | None = "e7b39c60d1f4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


# Frozen literals: this revision must not change if the model changes.
APP_ROLE = "lawbyai_app"
TABLE = "chunk"


def upgrade() -> None:
    """Create the table and grant the app role what it needs."""
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.create_table(
        TABLE,
        sa.Column("document_id", sa.String(64), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("start_offset", sa.Integer(), nullable=False),
        sa.Column("end_offset", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("source_url", sa.String(1024), nullable=False),
        sa.Column("area", sa.Text(), nullable=True),
        sa.Column("jurisdiction", sa.Text(), nullable=True),
        sa.Column("doc_type", sa.Text(), nullable=True),
        sa.Column("doc_date", sa.Date(), nullable=True),
        sa.Column("search_vector", TSVECTOR(), nullable=False),
        sa.PrimaryKeyConstraint("document_id", "position", name="pk_chunk"),
        sa.ForeignKeyConstraint(
            ["document_id"],
            ["legal_document.id"],
            name="fk_chunk_document_id",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint("position >= 0", name="ck_chunk_position"),
        sa.CheckConstraint(
            "start_offset >= 0 AND end_offset - start_offset = char_length(text) "
            "AND end_offset > start_offset",
            name="ck_chunk_offsets",
        ),
    )
    op.execute(f"REVOKE ALL ON public.{TABLE} FROM {APP_ROLE}")
    op.execute(f"GRANT SELECT, INSERT, DELETE ON public.{TABLE} TO {APP_ROLE}")


def downgrade() -> None:
    """Drop the table; the document processor can make the chunks again."""
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.drop_table(TABLE)

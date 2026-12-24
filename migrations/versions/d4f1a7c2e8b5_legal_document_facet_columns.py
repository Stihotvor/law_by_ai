"""legal_document facet columns: doc_type, jurisdiction and area

The columns are nullable and have no default, so the table is not rewritten and
existing rows keep NULL. A CHECK limits ``area`` to the areas of the charter.

Revision ID: d4f1a7c2e8b5
Revises: d1c7a5e09b34
Create Date: 2026-12-24 20:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d4f1a7c2e8b5"
down_revision: str | Sequence[str] | None = "d1c7a5e09b34"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


TABLE = "legal_document"
# Frozen literals: this revision must not change if ``LegalArea`` changes.
CHECK_NAME = "ck_legal_document_area"
CHECK_SQL = "area IN ('family', 'child_care', 'taxes', 'anti_discrimination')"


def upgrade() -> None:
    """Add the three columns and the CHECK on ``area``."""
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.add_column(TABLE, sa.Column("doc_type", sa.String(length=128), nullable=True))
    op.add_column(TABLE, sa.Column("jurisdiction", sa.String(length=16), nullable=True))
    op.add_column(TABLE, sa.Column("area", sa.String(length=32), nullable=True))
    op.create_check_constraint(CHECK_NAME, TABLE, CHECK_SQL)


def downgrade() -> None:
    """Drop the CHECK and the columns. The facet values are lost."""
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.drop_constraint(CHECK_NAME, TABLE, type_="check")
    op.drop_column(TABLE, "area")
    op.drop_column(TABLE, "jurisdiction")
    op.drop_column(TABLE, "doc_type")

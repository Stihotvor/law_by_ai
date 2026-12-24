"""legal_document index on tenant_id, status, last_updated and id

``CONCURRENTLY`` cannot run in a transaction, so ``autocommit_block`` commits the
revisions before this one first. This revision therefore holds the index only: a
failed build leaves the database at the revision before it. A failed build also
leaves an invalid index, so the upgrade drops the name first and can run again.

Revision ID: e7b39c60d1f4
Revises: d4f1a7c2e8b5
Create Date: 2026-12-24 20:10:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e7b39c60d1f4"
down_revision: str | Sequence[str] | None = "d4f1a7c2e8b5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


TABLE = "legal_document"
INDEX = "ix_legal_document_tenant_status_updated"


def upgrade() -> None:
    """Build the index without blocking writes."""
    with op.get_context().autocommit_block():
        op.drop_index(INDEX, table_name=TABLE, if_exists=True, postgresql_concurrently=True)
        op.create_index(
            INDEX,
            TABLE,
            ["tenant_id", "status", sa.text("last_updated DESC"), sa.text("id DESC")],
            postgresql_concurrently=True,
        )


def downgrade() -> None:
    """Drop the index without blocking writes."""
    with op.get_context().autocommit_block():
        op.drop_index(INDEX, table_name=TABLE, if_exists=True, postgresql_concurrently=True)

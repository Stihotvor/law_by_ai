"""legal_document index on tenant_id and source

For the source filter of the document list and the list of distinct sources.
``CONCURRENTLY`` needs its own revision; see ``e7b39c60d1f4``.

Revision ID: a2c5e81f7d36
Revises: e7b39c60d1f4
Create Date: 2026-12-24 21:00:00.000000
"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a2c5e81f7d36"
down_revision: str | Sequence[str] | None = "e7b39c60d1f4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


TABLE = "legal_document"
INDEX = "ix_legal_document_tenant_source"


def upgrade() -> None:
    """Build the index without blocking writes; drop a leftover of a failed build first."""
    with op.get_context().autocommit_block():
        op.drop_index(INDEX, table_name=TABLE, if_exists=True, postgresql_concurrently=True)
        op.create_index(INDEX, TABLE, ["tenant_id", "source"], postgresql_concurrently=True)


def downgrade() -> None:
    """Drop the index without blocking writes."""
    with op.get_context().autocommit_block():
        op.drop_index(INDEX, table_name=TABLE, if_exists=True, postgresql_concurrently=True)

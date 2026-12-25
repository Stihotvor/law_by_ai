"""legal_document, rejected_document: source URL indexes with no size limit

A B-tree entry holds about 2,700 bytes. A source URL of 1,024 characters can need
4,096 bytes in UTF-8, so a long URL in a non-Latin script could not be saved or
rejected.

- ``uq_legal_document_source_url_norm_tenant`` is unique on the MD5 of the normalized
  URL and the tenant. The name, ``NULLS NOT DISTINCT`` and the filter stay.
- The two URL indexes of ``rejected_document`` become hash indexes. They are only used
  for equality.

No row changes. The swap is one transaction, so the unique rule never has a gap.

The downgrade builds the old indexes again. It fails, and changes nothing, while a
stored URL is too large for them.

Lock: both tables stay locked until the end; ``lock_timeout`` of 5 s fails fast.

Revision ID: b3e9d5a17c62
Revises: f28b6d0e1a42
Create Date: 2026-12-25 16:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b3e9d5a17c62"
down_revision: str | Sequence[str] | None = "f28b6d0e1a42"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


DOCUMENT = "legal_document"
UNIQUE_INDEX = "uq_legal_document_source_url_norm_tenant"
REJECTED = "rejected_document"
REJECTED_COLUMNS = ("source_url", "source_url_norm")


def _swap(url_key: str | sa.TextClause, rejected_using: str) -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.drop_index(UNIQUE_INDEX, table_name=DOCUMENT)
    op.create_index(
        UNIQUE_INDEX,
        DOCUMENT,
        [url_key, "tenant_id"],
        unique=True,
        postgresql_nulls_not_distinct=True,
        postgresql_where=sa.text("source_url_norm <> ''"),
    )
    for column in REJECTED_COLUMNS:
        name = f"ix_{REJECTED}_{column}"
        op.drop_index(name, table_name=REJECTED)
        op.create_index(name, REJECTED, [column], postgresql_using=rejected_using)


def upgrade() -> None:
    """Index the hash of each URL."""
    _swap(sa.text("md5(source_url_norm)"), "hash")


def downgrade() -> None:
    """Index the URLs themselves again."""
    _swap("source_url_norm", "btree")

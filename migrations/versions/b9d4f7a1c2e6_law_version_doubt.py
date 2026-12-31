"""law_version.doubt: why a wording needs review

Rows built before have an empty value until the indexing job builds the law again.

Revision ID: b9d4f7a1c2e6
Revises: a6c3e9f1b5d8
Create Date: 2026-12-31 15:00:00.000000
"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b9d4f7a1c2e6"
down_revision: str | Sequence[str] | None = "a6c3e9f1b5d8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add the column; the grants of the table cover it."""
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute("ALTER TABLE public.law_version ADD COLUMN doubt text NOT NULL DEFAULT ''")


def downgrade() -> None:
    """Drop the column."""
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute("ALTER TABLE public.law_version DROP COLUMN doubt")

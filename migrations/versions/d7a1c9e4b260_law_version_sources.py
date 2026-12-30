"""law_version: the law's name, the article's place and the text that prints the wording

Rows built before have empty values until the indexing job builds the law again.

Revision ID: d7a1c9e4b260
Revises: e8a4b17c3f20
Create Date: 2026-12-29 22:00:00.000000
"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d7a1c9e4b260"
down_revision: str | Sequence[str] | None = "e8a4b17c3f20"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Frozen literals: this revision must not change if the model changes.
UPGRADE_SQL = """
ALTER TABLE public.law_version
  ADD COLUMN law_title  text        NOT NULL DEFAULT '',
  ADD COLUMN location   text        NOT NULL DEFAULT '',
  ADD COLUMN printed_in varchar(32) NOT NULL DEFAULT ''
"""


def upgrade() -> None:
    """Add the three columns; the grants of the table cover them."""
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute(UPGRADE_SQL)


def downgrade() -> None:
    """Drop the columns."""
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute(
        "ALTER TABLE public.law_version "
        "DROP COLUMN law_title, DROP COLUMN location, DROP COLUMN printed_in"
    )

"""citation.verify_with_office / citation.last_checked: kept with a saved checklist

Two nullable columns. Existing rows keep both empty. The grants and the forced row level
security of the table cover them.

The CHECK is added NOT VALID and validated in a second transaction, so the scan does not
block readers. The columns are committed before the validation, so every statement of the
upgrade can run again after a lock timeout there.

Revision ID: f1b4c8d2a6e9
Revises: d7a1c9e4b260
Create Date: 2026-12-31 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "f1b4c8d2a6e9"
down_revision: str | Sequence[str] | None = "d7a1c9e4b260"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Frozen literals: this revision must not change if the model changes.
TABLE = "public.citation"
CK_OFFICE = "ck_citation_office"
STORED_ROWS_SQL = "SELECT count(*) FROM public.citation WHERE verify_with_office IS NOT NULL"

ADD_COLUMNS_SQL = f"""
ALTER TABLE {TABLE}
  ADD COLUMN IF NOT EXISTS verify_with_office text,
  ADD COLUMN IF NOT EXISTS last_checked       date
"""

ADD_CK_SQL = f"""
ALTER TABLE {TABLE} ADD CONSTRAINT {CK_OFFICE} CHECK (
  (verify_with_office IS NULL AND last_checked IS NULL)
  OR (verify_with_office IS NOT NULL AND last_checked IS NOT NULL
      AND btrim(verify_with_office) <> '')
) NOT VALID
"""


def upgrade() -> None:
    """Add the columns and the CHECK NOT VALID, then validate in a separate transaction."""
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute(ADD_COLUMNS_SQL)
    op.execute(f"ALTER TABLE {TABLE} DROP CONSTRAINT IF EXISTS {CK_OFFICE}")
    op.execute(ADD_CK_SQL)
    with op.get_context().autocommit_block():
        op.execute("SET lock_timeout = '5s'")
        op.execute(f"ALTER TABLE {TABLE} VALIDATE CONSTRAINT {CK_OFFICE}")


def downgrade() -> None:
    """Drop the columns. Stops, changing nothing, while any row holds a note."""
    op.execute("SET LOCAL lock_timeout = '5s'")
    # With FORCE on, the owner sees 0 rows and the guard below would pass on a full table.
    op.execute(f"ALTER TABLE {TABLE} NO FORCE ROW LEVEL SECURITY")
    op.execute(f"LOCK TABLE {TABLE} IN ACCESS EXCLUSIVE MODE")
    rows = op.get_bind().execute(sa.text(STORED_ROWS_SQL)).scalar_one()
    if rows:
        raise RuntimeError(
            f"citation holds {rows} rows with an office note: export them, then erase, then retry"
        )
    op.execute(
        f"ALTER TABLE {TABLE} "
        f"DROP CONSTRAINT {CK_OFFICE}, "
        "DROP COLUMN last_checked, "
        "DROP COLUMN verify_with_office"
    )
    op.execute(f"ALTER TABLE {TABLE} FORCE ROW LEVEL SECURITY")

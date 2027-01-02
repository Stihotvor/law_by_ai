"""procedure.translations / procedure_step.translations: other languages of a procedure

Two JSONB objects, empty for the rows that exist. The table grants cover new columns. The
tables hold a few rows, so the CHECK is validated at once.

Revision ID: c3e9a1f7b504
Revises: a4c9e2d7b513
Create Date: 2027-01-02 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c3e9a1f7b504"
down_revision: str | Sequence[str] | None = "a4c9e2d7b513"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Frozen literals: this revision must not change if the model changes.
TABLES = ("procedure", "procedure_step")
# Older code cannot read a version 3 revision, also a draft.
NEWER_ROWS_SQL = (
    "SELECT count(*) FROM public.procedure_revision WHERE content->>'schema_version' = '3'"
)


def upgrade() -> None:
    """Add the columns with an empty object and the CHECK that keeps them objects."""
    op.execute("SET LOCAL lock_timeout = '5s'")
    for table in TABLES:
        op.execute(
            f"ALTER TABLE public.{table} ADD COLUMN translations jsonb NOT NULL DEFAULT '{{}}', "
            f"ADD CONSTRAINT ck_{table}_translations "
            "CHECK (jsonb_typeof(translations) = 'object')"
        )


def downgrade() -> None:
    """Drop the columns. Stops, changing nothing, while a version 3 revision exists."""
    op.execute("SET LOCAL lock_timeout = '5s'")
    count = op.get_bind().execute(sa.text(NEWER_ROWS_SQL)).scalar_one()
    if count:
        raise RuntimeError(f"cannot downgrade: {count} procedure revisions use schema version 3")
    for table in TABLES:
        op.execute(f"ALTER TABLE public.{table} DROP COLUMN translations")

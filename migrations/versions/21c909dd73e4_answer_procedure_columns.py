"""answer.procedure_slug / answer.procedure_revision: pointer to a saved checklist

Adds two nullable columns to ``public.answer`` so a saved answer keeps the slug
and revision of the procedure its checklist came from. No foreign key is
possible here (``procedure_revision`` has no slug column; see the design
record) and no new index (nothing filters by these columns).

Lock safety: this repo's ``migrations/env.py`` runs a whole ``alembic upgrade``
in one transaction, so a plain ``ADD CONSTRAINT ... CHECK (...) NOT VALID``
followed by ``VALIDATE CONSTRAINT`` in that same transaction gives no benefit —
the ``ACCESS EXCLUSIVE`` lock the ``NOT VALID`` add takes is held until commit
regardless. The upgrade therefore adds the columns and the three constraints
``NOT VALID`` in the default transaction (metadata-only, fast), then opens
``op.get_context().autocommit_block()`` — a second, separate transaction whose
commit at the block boundary releases that lock before each ``VALIDATE
CONSTRAINT`` runs, so the validation scan only needs ``SHARE UPDATE
EXCLUSIVE`` and never blocks readers or writers.

The downgrade mirrors ``e5a3c91d7b24``/``b7d2e4f9a613`` (stop, and change
nothing, while rows hold data this would lose) but, unlike those, does not
drop the whole table: dropping the columns leaves ``answer`` in place, so the
downgrade must itself restore ``FORCE ROW LEVEL SECURITY`` after the drop, or
the table owner would see unforced RLS afterwards.

Revision ID: 21c909dd73e4
Revises: b7d2e4f9a613
Create Date: 2026-12-22 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "21c909dd73e4"
down_revision: str | Sequence[str] | None = "b7d2e4f9a613"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


# Frozen literals: this revision must not change if the model changes.
TABLE = "public.answer"
CK_PROCEDURE = "ck_answer_procedure"
CK_SLUG = "ck_answer_procedure_slug"
CK_REVISION = "ck_answer_procedure_revision"
PROCEDURE_ROWS_SQL = "SELECT count(*) FROM public.answer WHERE procedure_slug IS NOT NULL"

ADD_COLUMNS_SQL = f"""
ALTER TABLE {TABLE}
  ADD COLUMN procedure_slug     varchar(128),
  ADD COLUMN procedure_revision integer
"""

ADD_CK_PROCEDURE_SQL = f"""
ALTER TABLE {TABLE} ADD CONSTRAINT {CK_PROCEDURE} CHECK (
  (procedure_slug IS NULL AND procedure_revision IS NULL)
  OR (kind = 'answer' AND procedure_slug IS NOT NULL AND procedure_revision IS NOT NULL)
) NOT VALID
"""

ADD_CK_SLUG_SQL = f"""
ALTER TABLE {TABLE} ADD CONSTRAINT {CK_SLUG}
  CHECK (procedure_slug ~ '^[a-z0-9]+(-[a-z0-9]+)*$') NOT VALID
"""

ADD_CK_REVISION_SQL = f"""
ALTER TABLE {TABLE} ADD CONSTRAINT {CK_REVISION}
  CHECK (procedure_revision >= 1) NOT VALID
"""


def upgrade() -> None:
    """Add the columns and constraints NOT VALID, then validate in a separate transaction."""
    op.execute("SET LOCAL lock_timeout = '5s'")
    # ADD COLUMN with no default and no NOT NULL is metadata-only: safe to combine
    # with the three NOT VALID adds in this first, short transaction.
    op.execute(ADD_COLUMNS_SQL)
    op.execute(ADD_CK_PROCEDURE_SQL)
    op.execute(ADD_CK_SLUG_SQL)
    op.execute(ADD_CK_REVISION_SQL)
    with op.get_context().autocommit_block():
        # No LOCAL: each statement below is its own transaction inside this block,
        # so lock_timeout must be set (non-locally) for every one of them.
        op.execute("SET lock_timeout = '5s'")
        op.execute(f"ALTER TABLE {TABLE} VALIDATE CONSTRAINT {CK_PROCEDURE}")
        op.execute(f"ALTER TABLE {TABLE} VALIDATE CONSTRAINT {CK_SLUG}")
        op.execute(f"ALTER TABLE {TABLE} VALIDATE CONSTRAINT {CK_REVISION}")


def downgrade() -> None:
    """Drop the columns and constraints. Stops, changing nothing, while any row holds a procedure.

    Restores FORCE ROW LEVEL SECURITY, which step 2 below lifts and which the
    migrations this mirrors never need to restore (they drop the whole table
    instead of just these two columns).
    """
    op.execute("SET LOCAL lock_timeout = '5s'")
    # With FORCE on, the owner sees 0 rows and the guard below would pass on a full table.
    op.execute(f"ALTER TABLE {TABLE} NO FORCE ROW LEVEL SECURITY")
    # Block new procedure-bearing rows between the count and the drop.
    op.execute(f"LOCK TABLE {TABLE} IN ACCESS EXCLUSIVE MODE")
    rows = op.get_bind().execute(sa.text(PROCEDURE_ROWS_SQL)).scalar_one()
    if rows:
        raise RuntimeError(
            f"answer holds {rows} rows with a procedure set: export them, then erase, then retry"
        )
    op.execute(
        f"ALTER TABLE {TABLE} "
        f"DROP CONSTRAINT {CK_REVISION}, "
        f"DROP CONSTRAINT {CK_SLUG}, "
        f"DROP CONSTRAINT {CK_PROCEDURE}, "
        "DROP COLUMN procedure_revision, "
        "DROP COLUMN procedure_slug"
    )
    op.execute(f"ALTER TABLE {TABLE} FORCE ROW LEVEL SECURITY")

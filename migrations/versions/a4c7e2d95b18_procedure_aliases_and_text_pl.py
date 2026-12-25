"""procedure.aliases and procedure_step.text_pl: Polish matching and Polish step text

``procedure.aliases`` holds the phrases the bureaucracy assistant matches a question
against. It is NOT NULL with the default ``'{}'``: a procedure with no alias is never
matched. A CHECK cannot use a subquery, so the blank-item CHECK joins the items with the
control character 0x1f and searches the text. A NULL item counts as blank.

``procedure_step.text_pl`` is nullable, unlike every earlier column of the procedure
tables: NULL means "no reviewed Polish text yet", and the assistant then shows the
English text. An empty default would hide that state.

Both columns are added without a table rewrite. The CHECKs scan the two small reference
tables. Table grants of ``lawbyai_app`` cover new columns, so no grant changes.

The downgrade drops both columns and keeps every row. ``procedure_revision.content`` is
not changed, so the dropped values stay in the history. Code from before this revision
cannot read a stored ``schema_version`` 2 row: see "Procedure aliases and Polish text" in
``docs/migrations.md`` for the rollback order.

Revision ID: a4c7e2d95b18
Revises: f2c9a7d41e60
Create Date: 2026-12-24 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY

# revision identifiers, used by Alembic.
revision: str = "a4c7e2d95b18"
down_revision: str | Sequence[str] | None = "f2c9a7d41e60"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


# Frozen literals: this revision must not change if the model changes.
PROCEDURE = "procedure"
STEP = "procedure_step"
ALIASES_NOT_BLANK = (
    "cardinality(aliases) = 0 OR "
    r"array_to_string(aliases, E'\x1f', '') !~ E'(^|\x1f)\\s*(\x1f|$)'"
)


def upgrade() -> None:
    """Add both columns with their CHECK constraints."""
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.add_column(
        PROCEDURE,
        sa.Column("aliases", ARRAY(sa.Text()), nullable=False, server_default=sa.text("'{}'")),
    )
    op.create_check_constraint("ck_procedure_aliases_max", PROCEDURE, "cardinality(aliases) <= 50")
    op.create_check_constraint("ck_procedure_aliases_not_blank", PROCEDURE, ALIASES_NOT_BLANK)
    op.add_column(STEP, sa.Column("text_pl", sa.Text(), nullable=True))
    op.create_check_constraint("ck_procedure_step_text_pl", STEP, "btrim(text_pl) <> ''")


def downgrade() -> None:
    """Drop both columns; their CHECK constraints go with them."""
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.drop_column(STEP, "text_pl")
    op.drop_column(PROCEDURE, "aliases")

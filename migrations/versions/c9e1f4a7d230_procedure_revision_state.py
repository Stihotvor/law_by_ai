"""procedure_revision.state: draft and approved revisions

An upload is stored as a draft. An approval makes the revision current. Every existing
revision was live at once, so it becomes ``approved``, with no approver on record. New rows
default to ``draft``: a writer that forgets the state cannot publish.

``procedure.revision`` becomes nullable. It is the newest approved revision, and NULL means
that the procedure has drafts only and no reader sees it.

``procedure_revision`` stays append-only in content. ``lawbyai_app`` gets UPDATE on the three
approval columns only, so it still cannot change the content, the actor or the time of a row.
A trigger makes an approval final: once a row is approved, nobody can change its approval
columns.

The downgrade stops, and changes nothing, while a draft exists: the code from before this
revision has no draft state. It drops who approved a revision and when.

Revision ID: c9e1f4a7d230
Revises: a4c7e2d95b18
Create Date: 2026-12-24 14:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c9e1f4a7d230"
down_revision: str | Sequence[str] | None = "a4c7e2d95b18"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


# Frozen literals: this revision must not change if the model changes.
APP_ROLE = "lawbyai_app"
PROCEDURE = "procedure"
REVISION = "procedure_revision"
APPROVAL_COLUMNS = "state, approved_by, approved_at"
FUNCTION = "public.procedure_revision_approval_is_final"
TRIGGER = "trg_procedure_revision_approval_is_final"
DRAFT_ROWS_SQL = f"SELECT count(*) FROM public.{REVISION} WHERE state = 'draft'"  # noqa: S608

FUNCTION_SQL = f"""
    CREATE FUNCTION {FUNCTION}() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path = pg_catalog, pg_temp
    AS $$
    BEGIN
        RAISE EXCEPTION 'an approved procedure revision cannot change'
            USING ERRCODE = 'check_violation';
    END;
    $$
"""
TRIGGER_SQL = f"""
    CREATE TRIGGER {TRIGGER}
    BEFORE UPDATE OF {APPROVAL_COLUMNS} ON public.{REVISION}
    FOR EACH ROW WHEN (OLD.state = 'approved')
    EXECUTE FUNCTION {FUNCTION}()
"""


def upgrade() -> None:
    """Add the approval columns, then the column grant and the trigger."""
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.alter_column(PROCEDURE, "revision", existing_type=sa.Integer(), nullable=True)
    # The first default fills the existing rows, the second one is for new rows.
    op.add_column(
        REVISION, sa.Column("state", sa.Text(), nullable=False, server_default="approved")
    )
    op.alter_column(REVISION, "state", existing_type=sa.Text(), server_default="draft")
    op.add_column(REVISION, sa.Column("approved_by", sa.Text(), nullable=True))
    op.add_column(REVISION, sa.Column("approved_at", sa.TIMESTAMP(timezone=True), nullable=True))
    op.create_check_constraint(
        "ck_procedure_revision_state", REVISION, "state IN ('draft', 'approved')"
    )
    op.create_check_constraint(
        "ck_procedure_revision_approval",
        REVISION,
        "(approved_by IS NULL) = (approved_at IS NULL) "
        "AND (state = 'approved' OR approved_by IS NULL)",
    )
    op.create_check_constraint(
        "ck_procedure_revision_approved_by", REVISION, "btrim(approved_by) <> ''"
    )
    op.execute(f"GRANT UPDATE ({APPROVAL_COLUMNS}) ON public.{REVISION} TO {APP_ROLE}")
    op.execute(FUNCTION_SQL)
    op.execute(f"REVOKE EXECUTE ON FUNCTION {FUNCTION}() FROM PUBLIC")
    op.execute(TRIGGER_SQL)


def downgrade() -> None:
    """Drop the approval columns. Stops, and changes nothing, while a draft exists."""
    op.execute("SET LOCAL lock_timeout = '5s'")
    # Block new drafts between the count and the drop.
    op.execute(f"LOCK TABLE public.{REVISION} IN ACCESS EXCLUSIVE MODE")
    drafts = op.get_bind().execute(sa.text(DRAFT_ROWS_SQL)).scalar_one()
    if drafts:
        raise RuntimeError(f"{REVISION} holds {drafts} drafts: approve or delete them, then retry")
    op.execute(f"DROP TRIGGER {TRIGGER} ON public.{REVISION}")
    op.execute(f"DROP FUNCTION {FUNCTION}()")
    # The column grant and the CHECK constraints go with the columns.
    for column in ("approved_at", "approved_by", "state"):
        op.drop_column(REVISION, column)
    op.alter_column(PROCEDURE, "revision", existing_type=sa.Integer(), nullable=False)

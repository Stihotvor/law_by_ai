"""audit action erase_user_data (seventh name)

``admin_action_audit.action`` also accepts ``erase_user_data``: a user erased their own
stored data (actor and target are the same user), or an admin erased the data of a user.

The downgrade stops, and changes nothing, when an audit row uses the new name (the
transaction rolls back).

Revision ID: c7e2b95a4d18
Revises: d4c8a1e97f36
Create Date: 2026-12-24 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c7e2b95a4d18"
down_revision: str | Sequence[str] | None = "d4c8a1e97f36"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


# Frozen literals: this revision must not change if the model changes.
AUDIT = "public.admin_action_audit"
CHECK_NAME = "ck_admin_action_audit_action"
NEW_ACTION = "erase_user_data"
OLD_ACTIONS = (
    "create_user",
    "deactivate_user",
    "activate_user",
    "promote_user",
    "demote_user",
    "reset_password",
)
NEW_ACTION_ROWS_SQL = sa.text("SELECT count(*) FROM public.admin_action_audit WHERE action = :name")


def _replace_check(actions: Sequence[str]) -> None:
    names = ", ".join(f"'{a}'" for a in actions)
    op.execute(f"ALTER TABLE {AUDIT} DROP CONSTRAINT {CHECK_NAME}")
    op.execute(f"ALTER TABLE {AUDIT} ADD CONSTRAINT {CHECK_NAME} CHECK (action IN ({names}))")


def upgrade() -> None:
    """Upgrade schema: seven-name CHECK."""
    # Fail fast instead of queueing behind long transactions.
    op.execute("SET LOCAL lock_timeout = '5s'")
    _replace_check((*OLD_ACTIONS, NEW_ACTION))


def downgrade() -> None:
    """Downgrade schema: six-name CHECK. Raises when an audit row uses the new name."""
    op.execute("SET LOCAL lock_timeout = '5s'")
    # FORCE binds the owner too: lift it so the owner counts every row.
    op.execute(f"ALTER TABLE {AUDIT} NO FORCE ROW LEVEL SECURITY")
    rows = op.get_bind().execute(NEW_ACTION_ROWS_SQL, {"name": NEW_ACTION}).scalar_one()
    if rows:
        raise RuntimeError(f"admin_action_audit holds {rows} rows with action {NEW_ACTION}")
    _replace_check(OLD_ACTIONS)
    op.execute(f"ALTER TABLE {AUDIT} FORCE ROW LEVEL SECURITY")

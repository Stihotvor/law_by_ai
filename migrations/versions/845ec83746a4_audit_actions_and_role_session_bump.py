"""audit actions (six names) and session version bump on role

``admin_action_audit.action`` accepts six names: ``create_user``,
``deactivate_user``, ``activate_user``, ``promote_user``, ``demote_user`` and
``reset_password``. ``trg_users_session_version`` also fires when ``role``
changes, once per real change. The function ``users_bump_session_version`` stays.

Lock order matches the app (``users`` first, then ``admin_action_audit``), in both
directions. The downgrade stops, and changes nothing, when an audit row uses one of
the four new names (the transaction rolls back).

Revision ID: 845ec83746a4
Revises: a8d3f6b21c09
Create Date: 2026-12-12 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "845ec83746a4"
down_revision: str | Sequence[str] | None = "a8d3f6b21c09"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


# Frozen literals: this revision must not change if the model changes.
FUNCTION = "users_bump_session_version"
TRIGGER = "trg_users_session_version"
AUDIT = "public.admin_action_audit"
CHECK_NAME = "ck_admin_action_audit_action"
OLD_ACTIONS = ("create_user", "deactivate_user")
NEW_ACTIONS = (*OLD_ACTIONS, "activate_user", "promote_user", "demote_user", "reset_password")
NEW_ACTION_ROWS_SQL = sa.text(
    "SELECT count(*) FROM public.admin_action_audit WHERE action <> ALL(:names)"
)
OLD_COLUMNS = ("is_active", "password_hash")
NEW_COLUMNS = (*OLD_COLUMNS, "role")


def _names(values: Sequence[str]) -> str:
    return ", ".join(f"'{v}'" for v in values)


def _trigger_sql(columns: Sequence[str]) -> str:
    when = "\n              OR ".join(f"OLD.{c} IS DISTINCT FROM NEW.{c}" for c in columns)
    return f"""
        CREATE TRIGGER {TRIGGER}
        BEFORE UPDATE OF {", ".join(columns)} ON users
        FOR EACH ROW
        WHEN ({when})
        EXECUTE FUNCTION {FUNCTION}()
    """


def _replace_check(actions: Sequence[str]) -> None:
    op.execute(f"ALTER TABLE {AUDIT} DROP CONSTRAINT {CHECK_NAME}")
    op.execute(
        f"ALTER TABLE {AUDIT} ADD CONSTRAINT {CHECK_NAME} CHECK (action IN ({_names(actions)}))"
    )


def upgrade() -> None:
    """Upgrade schema: trigger on role (users first), then six-name CHECK."""
    # Fail fast instead of queueing behind long transactions.
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute(f"DROP TRIGGER {TRIGGER} ON users")
    op.execute(_trigger_sql(NEW_COLUMNS))
    _replace_check(NEW_ACTIONS)


def downgrade() -> None:
    """Downgrade schema: old trigger (users first), then the two-name CHECK.

    Raises, and changes nothing, when an audit row uses a new action name.
    """
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute(f"DROP TRIGGER {TRIGGER} ON users")
    op.execute(_trigger_sql(OLD_COLUMNS))
    # FORCE binds the owner too: lift it so the owner counts every row.
    op.execute(f"ALTER TABLE {AUDIT} NO FORCE ROW LEVEL SECURITY")
    rows = op.get_bind().execute(NEW_ACTION_ROWS_SQL, {"names": list(OLD_ACTIONS)}).scalar_one()
    if rows:
        new_names = _names(tuple(a for a in NEW_ACTIONS if a not in OLD_ACTIONS))
        raise RuntimeError(f"admin_action_audit holds {rows} rows with new actions: {new_names}")
    _replace_check(OLD_ACTIONS)
    op.execute(f"ALTER TABLE {AUDIT} FORCE ROW LEVEL SECURITY")

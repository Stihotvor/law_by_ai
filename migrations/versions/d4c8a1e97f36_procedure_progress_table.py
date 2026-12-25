"""procedure_progress table with tenant RLS and a batched retention purge

Adds ``public.procedure_progress``: one row per step that a user ticked, with the
procedure revision of the tick. Forced row level security matches only the tenant in
``app.current_tenant``. The composite foreign key to ``users (tenant_id, id)`` stops a
row that names a user of another tenant. The key to ``procedure`` is RESTRICT. There is
no key to ``procedure_step``, because each import replaces the steps.

``lawbyai_app`` gets SELECT, INSERT and DELETE, no UPDATE. The only cross-tenant path is
``public.purge_expired_progress``, a SECURITY DEFINER function owned by ``lawbyai_auth``.
The ticks of a user on one procedure expire together, when the newest one is older than
the retention period (at least 30 days). One call deletes at most one batch of rows.

The upgrade checks its prerequisites first and changes nothing when one fails.
The downgrade stops, and changes nothing, while the table holds rows.

Revision ID: d4c8a1e97f36
Revises: c9d4b72e15a8
Create Date: 2026-12-24 22:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d4c8a1e97f36"
down_revision: str | Sequence[str] | None = "c9d4b72e15a8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


# Frozen literals: this revision must not change if the model changes.
APP_ROLE = "lawbyai_app"
AUTH_ROLE = "lawbyai_auth"
TABLE = "public.procedure_progress"
PURGE_FUNCTION = "public.purge_expired_progress(integer, integer)"
PURGE_COLUMNS = "tenant_id, user_id, procedure_id, step_key, confirmed_at"
TENANT = "nullif(current_setting('app.current_tenant', true), '')"
ROLES_SQL = (
    "SELECT rolname, rolbypassrls, rolcanlogin FROM pg_roles "
    "WHERE rolname IN ('lawbyai_app', 'lawbyai_auth')"
)
MEMBERSHIP_SQL = "SELECT pg_has_role(current_user, 'lawbyai_auth', 'MEMBER')"
AUTH_SCHEMA_CREATE_SQL = "SELECT has_schema_privilege('lawbyai_auth', 'public', 'CREATE')"
ROWS_SQL = "SELECT count(*) FROM public.procedure_progress"

TABLE_SQL = f"""
CREATE TABLE {TABLE} (
  tenant_id     varchar(64)  NOT NULL,
  user_id       varchar(64)  NOT NULL,
  procedure_id  bigint       NOT NULL,
  step_key      varchar(64)  NOT NULL,
  revision      integer      NOT NULL,
  confirmed_at  timestamptz  NOT NULL DEFAULT now(),
  CONSTRAINT procedure_progress_pkey
    PRIMARY KEY (tenant_id, user_id, procedure_id, step_key),
  CONSTRAINT procedure_progress_tenant_fk FOREIGN KEY (tenant_id)
    REFERENCES public.tenants (id),
  CONSTRAINT procedure_progress_user_fk FOREIGN KEY (tenant_id, user_id)
    REFERENCES public.users (tenant_id, id),
  CONSTRAINT procedure_progress_procedure_fk FOREIGN KEY (procedure_id)
    REFERENCES public.procedure (id) ON DELETE RESTRICT,
  CONSTRAINT ck_procedure_progress_step_key
    CHECK (step_key ~ '^[a-z0-9]+(-[a-z0-9]+)*$'),
  CONSTRAINT ck_procedure_progress_revision CHECK (revision >= 1)
)
"""

PURGE_FUNCTION_SQL = """
CREATE FUNCTION public.purge_expired_progress(
    p_retention_days integer,
    p_batch integer DEFAULT 1000)
  RETURNS bigint
  LANGUAGE plpgsql VOLATILE STRICT SECURITY DEFINER
  SET search_path = pg_catalog, pg_temp
  SET lock_timeout = '5s'
AS $$
DECLARE
  v_count bigint;
  v_before timestamptz;
BEGIN
  IF p_retention_days < 30 THEN
    RAISE EXCEPTION 'retention must be at least 30 days' USING ERRCODE = '22023';
  END IF;
  IF p_batch < 1 OR p_batch > 10000 THEN
    RAISE EXCEPTION 'batch must be between 1 and 10000' USING ERRCODE = '22023';
  END IF;
  v_before := now() - make_interval(days => p_retention_days);
  DELETE FROM public.procedure_progress d
   USING (
     SELECT p.tenant_id, p.user_id, p.procedure_id, p.step_key
       FROM public.procedure_progress p
      WHERE p.confirmed_at < v_before
        AND NOT EXISTS (
          SELECT 1 FROM public.procedure_progress n
           WHERE n.tenant_id = p.tenant_id AND n.user_id = p.user_id
             AND n.procedure_id = p.procedure_id AND n.confirmed_at >= v_before)
      ORDER BY p.confirmed_at
      LIMIT p_batch) e
   WHERE d.tenant_id = e.tenant_id AND d.user_id = e.user_id
     AND d.procedure_id = e.procedure_id AND d.step_key = e.step_key
     AND d.confirmed_at < v_before;
  GET DIAGNOSTICS v_count = ROW_COUNT;
  RETURN v_count;
END
$$
"""


def upgrade() -> None:
    """Upgrade schema: check prerequisites, then table, index, RLS, grants and purge function."""
    op.execute("SET LOCAL lock_timeout = '5s'")
    _check_prerequisites()
    op.execute(TABLE_SQL)
    op.execute(f"CREATE INDEX ix_procedure_progress_confirmed_at ON {TABLE} (confirmed_at)")
    op.execute(f"ALTER TABLE {TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {TABLE} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY procedure_progress_isolation ON {TABLE} "
        f"USING (tenant_id = {TENANT}) WITH CHECK (tenant_id = {TENANT})"
    )
    op.execute(f"REVOKE ALL ON {TABLE} FROM PUBLIC")
    op.execute(f"REVOKE ALL ON {TABLE} FROM {APP_ROLE}")
    op.execute(f"GRANT SELECT, INSERT, DELETE ON {TABLE} TO {APP_ROLE}")
    # Cross-tenant retention purge: the only SECURITY DEFINER path.
    op.execute(f"GRANT SELECT ({PURGE_COLUMNS}), DELETE ON {TABLE} TO {AUTH_ROLE}")
    # Fix the ACL first, then hand the function to lawbyai_auth (the ACL moves with it).
    op.execute(PURGE_FUNCTION_SQL)
    op.execute(f"REVOKE EXECUTE ON FUNCTION {PURGE_FUNCTION} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {PURGE_FUNCTION} TO {APP_ROLE}")
    op.execute(f"ALTER FUNCTION {PURGE_FUNCTION} OWNER TO {AUTH_ROLE}")


def downgrade() -> None:
    """Downgrade schema: drop the purge function and the table.

    Stops, and changes nothing, when the table holds rows.
    """
    op.execute("SET LOCAL lock_timeout = '5s'")
    # With FORCE on, the owner sees 0 rows and the guard would pass on a full table.
    op.execute(f"ALTER TABLE {TABLE} NO FORCE ROW LEVEL SECURITY")
    # Block new rows between the count and the drop.
    op.execute(f"LOCK TABLE {TABLE} IN ACCESS EXCLUSIVE MODE")
    rows = op.get_bind().execute(sa.text(ROWS_SQL)).scalar_one()
    if rows:
        raise RuntimeError(
            f"procedure_progress holds {rows} rows: export them, then erase, then retry"
        )
    op.execute(f"SET LOCAL ROLE {AUTH_ROLE}")
    op.execute(f"DROP FUNCTION IF EXISTS {PURGE_FUNCTION}")
    op.execute("RESET ROLE")
    op.execute(f"DROP TABLE {TABLE}")  # the grants of both roles go with the table


def _check_prerequisites() -> None:
    """Raise RuntimeError naming each missing role, wrong attribute or missing right."""
    bind = op.get_bind()
    roles = {row[0]: (bool(row[1]), bool(row[2])) for row in bind.execute(sa.text(ROLES_SQL))}
    problems = [f"role {r} does not exist" for r in (APP_ROLE, AUTH_ROLE) if r not in roles]
    if AUTH_ROLE in roles:
        if roles[AUTH_ROLE] != (True, False):
            problems.append(f"role {AUTH_ROLE} must have rolbypassrls true and rolcanlogin false")
        # Both rights are needed for ALTER FUNCTION ... OWNER TO lawbyai_auth.
        if not bind.execute(sa.text(MEMBERSHIP_SQL)).scalar_one():
            problems.append(f"migration role must be a member of {AUTH_ROLE}")
        if not bind.execute(sa.text(AUTH_SCHEMA_CREATE_SQL)).scalar_one():
            problems.append(f"role {AUTH_ROLE} needs CREATE on schema public")
    if problems:
        raise RuntimeError("procedure-progress prerequisites not met: " + "; ".join(problems))

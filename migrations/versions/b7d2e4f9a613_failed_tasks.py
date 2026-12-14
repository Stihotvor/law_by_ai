"""failed_tasks registry with tenant RLS and a batched retention purge

Adds ``public.failed_tasks``: one row per Celery task that ended in failure
(retries over or a permanent error). The row holds an allowlisted ``args`` object
(at most 4096 bytes), the error class name and a reason code, never a traceback.
Forced row level security matches only the tenant in ``app.current_tenant``.

``lawbyai_app`` gets SELECT, INSERT and UPDATE of ``state`` and ``retried_at``;
it cannot delete. The only cross-tenant path is ``public.purge_failed_tasks``, a
SECURITY DEFINER function owned by ``lawbyai_auth`` that deletes at most one batch
of rows older than 30 days.

The upgrade checks its prerequisites first and changes nothing when one fails.

The downgrade drops the table and its rows. Losing registry rows is accepted: they
are re-creatable failure records, not source data.

Revision ID: b7d2e4f9a613
Revises: 845ec83746a4
Create Date: 2026-12-14 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b7d2e4f9a613"
down_revision: str | Sequence[str] | None = "845ec83746a4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


# Frozen literals: this revision must not change if the model changes.
APP_ROLE = "lawbyai_app"
AUTH_ROLE = "lawbyai_auth"
PURGE_FUNCTION = "public.purge_failed_tasks(integer, integer)"
TENANT = "nullif(current_setting('app.current_tenant', true), '')"
ROLES_SQL = (
    "SELECT rolname, rolbypassrls, rolcanlogin FROM pg_roles "
    "WHERE rolname IN ('lawbyai_app', 'lawbyai_auth')"
)
OWNERS_SQL = """
    SELECT c.relname, pg_get_userbyid(c.relowner) = current_user,
           c.relrowsecurity, c.relforcerowsecurity
    FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
    WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p')
      AND c.relname IN ('tenants')
"""
MEMBERSHIP_SQL = "SELECT pg_has_role(current_user, 'lawbyai_auth', 'MEMBER')"
AUTH_SCHEMA_CREATE_SQL = "SELECT has_schema_privilege('lawbyai_auth', 'public', 'CREATE')"

FAILED_TASKS_SQL = r"""
CREATE TABLE public.failed_tasks (
  id           uuid         NOT NULL DEFAULT gen_random_uuid(),
  task_id      varchar(64)  NOT NULL,
  task_name    varchar(64)  NOT NULL,
  tenant_id    varchar(64)  NOT NULL,
  args         jsonb        NOT NULL,
  error_class  varchar(128) NOT NULL,
  reason_code  varchar(32)  NOT NULL,
  state        varchar(16)  NOT NULL DEFAULT 'failed',
  created_at   timestamptz  NOT NULL DEFAULT now(),
  retried_at   timestamptz,
  CONSTRAINT failed_tasks_pkey PRIMARY KEY (id),
  CONSTRAINT uq_failed_tasks_task_id UNIQUE (task_id),
  CONSTRAINT failed_tasks_tenant_fk FOREIGN KEY (tenant_id)
    REFERENCES public.tenants (id),
  CONSTRAINT ck_failed_tasks_task_name CHECK (task_name IN ('fetch_document')),
  CONSTRAINT ck_failed_tasks_args
    CHECK (jsonb_typeof(args) = 'object' AND octet_length(args::text) <= 4096),
  CONSTRAINT ck_failed_tasks_error_class
    CHECK (error_class ~ '^[A-Za-z_][A-Za-z0-9_.]{0,127}$'),
  CONSTRAINT ck_failed_tasks_reason_code
    CHECK (reason_code IN ('retries_exhausted', 'permanent')),
  CONSTRAINT ck_failed_tasks_state CHECK (state IN ('failed', 'requeued')),
  CONSTRAINT ck_failed_tasks_retried CHECK (
    (state = 'failed' AND retried_at IS NULL)
    OR (state = 'requeued' AND retried_at IS NOT NULL))
)
"""

PURGE_FUNCTION_SQL = """
CREATE FUNCTION public.purge_failed_tasks(
    p_retention_days integer,
    p_batch integer DEFAULT 1000)
  RETURNS bigint
  LANGUAGE plpgsql VOLATILE STRICT SECURITY DEFINER
  SET search_path = pg_catalog, pg_temp
  SET lock_timeout = '5s'
AS $$
DECLARE
  v_count bigint;
BEGIN
  IF p_retention_days < 30 THEN
    RAISE EXCEPTION 'retention must be at least 30 days' USING ERRCODE = '22023';
  END IF;
  IF p_batch < 1 OR p_batch > 10000 THEN
    RAISE EXCEPTION 'batch must be between 1 and 10000' USING ERRCODE = '22023';
  END IF;
  DELETE FROM public.failed_tasks
   WHERE id IN (
     SELECT id FROM public.failed_tasks
      WHERE created_at < now() - make_interval(days => p_retention_days)
      ORDER BY created_at
      LIMIT p_batch);
  GET DIAGNOSTICS v_count = ROW_COUNT;
  RETURN v_count;
END
$$
"""


def upgrade() -> None:
    """Upgrade schema: check prerequisites, then table, RLS, grants and purge function."""
    op.execute("SET LOCAL lock_timeout = '5s'")
    _check_prerequisites()
    op.execute(FAILED_TASKS_SQL)
    op.execute(
        "CREATE INDEX ix_failed_tasks_tenant_created "
        "ON public.failed_tasks (tenant_id, created_at DESC, id DESC)"
    )
    op.execute("CREATE INDEX ix_failed_tasks_created_at ON public.failed_tasks (created_at)")
    _enable_rls()
    _grant_table()
    _create_purge_function()


def downgrade() -> None:
    """Downgrade schema: drop the purge function and the table (rows are lost)."""
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute(f"SET LOCAL ROLE {AUTH_ROLE}")
    op.execute(f"DROP FUNCTION IF EXISTS {PURGE_FUNCTION}")
    op.execute("RESET ROLE")
    op.execute("REVOKE SELECT (id, created_at), DELETE ON public.failed_tasks FROM lawbyai_auth")
    op.execute("DROP TABLE public.failed_tasks")


def _check_prerequisites() -> None:
    """Raise RuntimeError naming each missing role, wrong owner or RLS gap."""
    bind = op.get_bind()
    roles = {row[0]: (bool(row[1]), bool(row[2])) for row in bind.execute(sa.text(ROLES_SQL))}
    problems = [f"role {r} does not exist" for r in (APP_ROLE, AUTH_ROLE) if r not in roles]
    if AUTH_ROLE in roles and roles[AUTH_ROLE] != (True, False):
        problems.append(f"role {AUTH_ROLE} must have rolbypassrls true and rolcanlogin false")
    if {APP_ROLE, AUTH_ROLE} <= roles.keys():
        problems += _auth_role_problems(bind)
    tables = {row[0]: row[1:] for row in bind.execute(sa.text(OWNERS_SQL))}
    problems += _table_problems("tenants", tables.get("tenants"))
    if problems:
        raise RuntimeError("failed-tasks prerequisites not met: " + "; ".join(problems))


def _auth_role_problems(bind: sa.Connection) -> list[str]:
    """Return problems that stop ALTER FUNCTION ... OWNER TO lawbyai_auth."""
    found = []
    if not bind.execute(sa.text(MEMBERSHIP_SQL)).scalar_one():
        found.append(f"migration role must be a member of {AUTH_ROLE}")
    if not bind.execute(sa.text(AUTH_SCHEMA_CREATE_SQL)).scalar_one():
        found.append(f"role {AUTH_ROLE} needs CREATE on schema public")
    return found


def _table_problems(name: str, state: Sequence[bool] | None) -> list[str]:
    """Return one message per problem of table *name*: missing, owner, RLS or FORCE."""
    if state is None:
        return [f"table {name} does not exist"]
    owned, enabled, forced = state
    found = []
    if not owned:
        found.append(f"table {name} is not owned by the migration role")
    if not (enabled and forced):
        found.append(f"row level security is not enabled and forced on {name}")
    return found


def _enable_rls() -> None:
    op.execute("ALTER TABLE public.failed_tasks ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE public.failed_tasks FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY failed_tasks_isolation ON public.failed_tasks FOR ALL "
        f"USING (tenant_id = {TENANT}) WITH CHECK (tenant_id = {TENANT})"
    )


def _grant_table() -> None:
    op.execute("REVOKE ALL ON public.failed_tasks FROM PUBLIC")
    op.execute(f"REVOKE ALL ON public.failed_tasks FROM {APP_ROLE}")
    op.execute(f"GRANT SELECT, INSERT ON public.failed_tasks TO {APP_ROLE}")
    op.execute(f"GRANT UPDATE (state, retried_at) ON public.failed_tasks TO {APP_ROLE}")
    # Cross-tenant retention purge: the only SECURITY DEFINER path.
    op.execute(f"GRANT SELECT (id, created_at), DELETE ON public.failed_tasks TO {AUTH_ROLE}")


def _create_purge_function() -> None:
    """Create the function, fix its ACL, then hand it to lawbyai_auth (ACL moves with it)."""
    op.execute(PURGE_FUNCTION_SQL)
    op.execute(f"REVOKE EXECUTE ON FUNCTION {PURGE_FUNCTION} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {PURGE_FUNCTION} TO {APP_ROLE}")
    op.execute(f"ALTER FUNCTION {PURGE_FUNCTION} OWNER TO {AUTH_ROLE}")

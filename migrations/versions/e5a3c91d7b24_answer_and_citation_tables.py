"""answer and citation tables with tenant RLS and a batched retention purge

Adds ``public.answer`` (parent) and ``public.citation`` (child), both with forced
row level security that matches only the tenant in ``app.current_tenant``. The
child carries ``tenant_id`` and a composite foreign key to ``answer (tenant_id,
id)``; ``answer`` has a composite foreign key to ``users (tenant_id, id)``.

Lock: ``ALTER TABLE users ADD CONSTRAINT ... UNIQUE`` takes an ACCESS EXCLUSIVE
lock on ``users`` and builds a unique index. Logins wait while it runs. The
``lock_timeout`` of 5 s makes the migration fail fast instead of blocking logins
behind a long queue. The ``users`` table is small, so the build takes milliseconds.

The upgrade checks its prerequisites first and changes nothing when one fails.
``lawbyai_app`` gets SELECT, INSERT and DELETE on ``answer`` and SELECT and INSERT
on ``citation`` (the foreign key cascade deletes child rows). The only cross-tenant
path is ``public.purge_expired_answers``, a SECURITY DEFINER function owned by
``lawbyai_auth`` that deletes at most one batch of answers older than 30 days.

The downgrade stops, and changes nothing, while ``answer`` holds rows.

Revision ID: e5a3c91d7b24
Revises: 11728fef4f4a
Create Date: 2026-11-28 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e5a3c91d7b24"
down_revision: str | Sequence[str] | None = "11728fef4f4a"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


# Frozen literals: this revision must not change if the model changes.
APP_ROLE = "lawbyai_app"
AUTH_ROLE = "lawbyai_auth"
PURGE_FUNCTION = "public.purge_expired_answers(integer, integer)"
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
      AND c.relname IN ('users', 'tenants')
"""
MEMBERSHIP_SQL = "SELECT pg_has_role(current_user, 'lawbyai_auth', 'MEMBER')"
AUTH_SCHEMA_CREATE_SQL = "SELECT has_schema_privilege('lawbyai_auth', 'public', 'CREATE')"
ANSWER_ROWS_SQL = "SELECT count(*) FROM public.answer"

ANSWER_SQL = """
CREATE TABLE public.answer (
  id          uuid         NOT NULL DEFAULT gen_random_uuid(),
  tenant_id   varchar(64)  NOT NULL,
  user_id     varchar(64)  NOT NULL,
  question    text         NOT NULL,
  kind        varchar(32)  NOT NULL,
  confidence  double precision,
  notice      text         NOT NULL,
  created_at  timestamptz  NOT NULL DEFAULT now(),
  CONSTRAINT answer_pkey PRIMARY KEY (id),
  CONSTRAINT uq_answer_tenant_id_id UNIQUE (tenant_id, id),
  CONSTRAINT answer_tenant_fk FOREIGN KEY (tenant_id)
    REFERENCES public.tenants (id),
  CONSTRAINT answer_user_fk FOREIGN KEY (tenant_id, user_id)
    REFERENCES public.users (tenant_id, id),
  CONSTRAINT ck_answer_kind
    CHECK (kind IN ('answer', 'no_reliable_answer')),
  CONSTRAINT ck_answer_question
    CHECK (btrim(question) <> '' AND char_length(question) <= 4000),
  CONSTRAINT ck_answer_notice
    CHECK (btrim(notice) <> '' AND char_length(notice) <= 2000),
  CONSTRAINT ck_answer_confidence CHECK (
    (kind = 'answer' AND confidence IS NOT NULL AND confidence BETWEEN 0 AND 1)
    OR (kind = 'no_reliable_answer' AND confidence IS NULL))
)
"""

CITATION_SQL = """
CREATE TABLE public.citation (
  answer_id   uuid             NOT NULL,
  tenant_id   varchar(64)      NOT NULL,
  position    smallint         NOT NULL,
  source_url  varchar(1024)    NOT NULL,
  quote       text             NOT NULL,
  confidence  double precision NOT NULL,
  law         text,
  article     text,
  paragraph   text,
  document_id varchar(64),
  CONSTRAINT citation_pkey PRIMARY KEY (answer_id, position),
  CONSTRAINT citation_answer_fk FOREIGN KEY (tenant_id, answer_id)
    REFERENCES public.answer (tenant_id, id) ON DELETE CASCADE,
  CONSTRAINT ck_citation_position CHECK (position BETWEEN 0 AND 99),
  CONSTRAINT ck_citation_source_url CHECK (btrim(source_url) <> ''),
  CONSTRAINT ck_citation_quote
    CHECK (btrim(quote) <> '' AND char_length(quote) <= 4000),
  CONSTRAINT ck_citation_law       CHECK (char_length(law) <= 200),
  CONSTRAINT ck_citation_article   CHECK (char_length(article) <= 200),
  CONSTRAINT ck_citation_paragraph CHECK (char_length(paragraph) <= 200),
  CONSTRAINT ck_citation_confidence CHECK (confidence BETWEEN 0 AND 1)
)
"""

PURGE_FUNCTION_SQL = """
CREATE FUNCTION public.purge_expired_answers(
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
  DELETE FROM public.answer
   WHERE id IN (
     SELECT id FROM public.answer
      WHERE created_at < now() - make_interval(days => p_retention_days)
      ORDER BY created_at
      LIMIT p_batch);
  GET DIAGNOSTICS v_count = ROW_COUNT;
  RETURN v_count;
END
$$
"""


def upgrade() -> None:
    """Upgrade schema: check prerequisites, then tables, RLS, grants and purge function."""
    op.execute("SET LOCAL lock_timeout = '5s'")
    _check_prerequisites()
    op.execute(
        "ALTER TABLE public.users ADD CONSTRAINT uq_users_tenant_id_id UNIQUE (tenant_id, id)"
    )
    op.execute(ANSWER_SQL)
    op.execute(CITATION_SQL)
    op.execute(
        "CREATE INDEX ix_answer_tenant_user_created "
        "ON public.answer (tenant_id, user_id, created_at DESC, id DESC)"
    )
    op.execute("CREATE INDEX ix_answer_created_at ON public.answer (created_at)")
    _enable_rls()
    _grant_tables()
    _create_purge_function()


def downgrade() -> None:
    """Downgrade schema: drop the purge function, both tables and the users key.

    Stops, and changes nothing, when ``answer`` holds rows.
    """
    op.execute("SET LOCAL lock_timeout = '5s'")
    # With FORCE on, the owner sees 0 rows and the guard would pass on a full table.
    op.execute("ALTER TABLE public.answer NO FORCE ROW LEVEL SECURITY")
    # Block new answer rows between the count and the drop.
    op.execute("LOCK TABLE public.answer IN ACCESS EXCLUSIVE MODE")
    rows = op.get_bind().execute(sa.text(ANSWER_ROWS_SQL)).scalar_one()
    if rows:
        raise RuntimeError(f"answer holds {rows} rows: export them, then erase, then retry")
    op.execute(f"SET LOCAL ROLE {AUTH_ROLE}")
    op.execute(f"DROP FUNCTION IF EXISTS {PURGE_FUNCTION}")
    op.execute("RESET ROLE")
    op.execute("REVOKE SELECT (id, created_at), DELETE ON public.answer FROM lawbyai_auth")
    op.execute("DROP TABLE public.citation")
    op.execute("DROP TABLE public.answer")
    op.execute("ALTER TABLE public.users DROP CONSTRAINT uq_users_tenant_id_id")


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
    for name in ("users", "tenants"):
        problems += _table_problems(name, tables.get(name))
    if problems:
        raise RuntimeError("answer-persistence prerequisites not met: " + "; ".join(problems))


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
    for table in ("answer", "citation"):
        op.execute(f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE public.{table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY {table}_isolation ON public.{table} "
            f"USING (tenant_id = {TENANT}) WITH CHECK (tenant_id = {TENANT})"
        )


def _grant_tables() -> None:
    for table in ("answer", "citation"):
        op.execute(f"REVOKE ALL ON public.{table} FROM PUBLIC")
        op.execute(f"REVOKE ALL ON public.{table} FROM {APP_ROLE}")
    op.execute(f"GRANT SELECT, INSERT, DELETE ON public.answer TO {APP_ROLE}")
    op.execute(f"GRANT SELECT, INSERT ON public.citation TO {APP_ROLE}")
    # Cross-tenant retention purge: the only SECURITY DEFINER path.
    op.execute(f"GRANT SELECT (id, created_at), DELETE ON public.answer TO {AUTH_ROLE}")


def _create_purge_function() -> None:
    """Create the function, fix its ACL, then hand it to lawbyai_auth (ACL moves with it)."""
    op.execute(PURGE_FUNCTION_SQL)
    op.execute(f"REVOKE EXECUTE ON FUNCTION {PURGE_FUNCTION} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {PURGE_FUNCTION} TO {APP_ROLE}")
    op.execute(f"ALTER FUNCTION {PURGE_FUNCTION} OWNER TO {AUTH_ROLE}")

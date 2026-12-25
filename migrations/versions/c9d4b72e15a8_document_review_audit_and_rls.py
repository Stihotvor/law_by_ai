"""document review audit, and row level security on legal_document

- ``document_review_audit``: one append-only row for each approve and reject.
- ``legal_document`` gets row level security for ``lawbyai_app``. A tenant reads its own
  and the shared (NULL tenant) rows and writes only its own. No tenant reads and writes
  the shared rows only.
- Review state is global, so an admin reviews rows of any tenant. ``approve_document``
  and ``reject_document`` do that. They are SECURITY DEFINER and write the audit row.
- ``search_document_ids`` keeps the full-text index in use: PostgreSQL does not use an
  index for ``@@`` under row level security, because the operator is not leakproof.

RLS is enabled but not forced on ``legal_document``. The owner only runs migrations, and
one that fills a column must reach every row.

Revision ID: c9d4b72e15a8
Revises: a2c5e81f7d36
Create Date: 2026-12-24 22:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import context, op

# revision identifiers, used by Alembic.
revision: str = "c9d4b72e15a8"
down_revision: str | Sequence[str] | None = "a2c5e81f7d36"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


# Frozen literals: this revision must not change if the model changes.
APP_ROLE = "lawbyai_app"
AUTH_ROLE = "lawbyai_auth"
TENANT = "nullif(current_setting('app.current_tenant', true), '')"
READABLE = f"(tenant_id IS NULL OR tenant_id = {TENANT})"
WRITABLE = f"(tenant_id IS NOT DISTINCT FROM {TENANT})"
AUDIT_ROWS_SQL = "SELECT count(*) FROM public.document_review_audit"
POLICIES = {
    "legal_document_select": f"FOR SELECT USING {READABLE}",
    "legal_document_insert": f"FOR INSERT WITH CHECK {WRITABLE}",
    "legal_document_update": f"FOR UPDATE USING {WRITABLE} WITH CHECK {WRITABLE}",
    "legal_document_delete": f"FOR DELETE USING {WRITABLE}",
}

AUDIT_SQL = """
CREATE TABLE public.document_review_audit (
  id          bigint       GENERATED ALWAYS AS IDENTITY,
  document_id varchar(64)  NOT NULL,
  tenant_id   varchar(64),
  action      varchar(16)  NOT NULL,
  actor       varchar(256) NOT NULL,
  at          timestamptz  NOT NULL DEFAULT now(),
  CONSTRAINT document_review_audit_pkey PRIMARY KEY (id),
  CONSTRAINT ck_document_review_audit_action CHECK (action IN ('approve', 'reject')),
  CONSTRAINT ck_document_review_audit_actor CHECK (btrim(actor) <> '')
)
"""

APPROVE = "public.approve_document(text, text, text)"
APPROVE_SQL = """
CREATE FUNCTION public.approve_document(p_id text, p_area text, p_actor text)
  RETURNS text
  LANGUAGE plpgsql VOLATILE SECURITY DEFINER
  SET search_path = pg_catalog, pg_temp
AS $$
DECLARE
  v_tenant public.legal_document.tenant_id%TYPE;
BEGIN
  UPDATE public.legal_document
     SET status = 'approved', area = coalesce(p_area, area)
   WHERE id = p_id AND status = 'needs_review'
  RETURNING tenant_id INTO v_tenant;
  IF FOUND THEN
    INSERT INTO public.document_review_audit (document_id, tenant_id, action, actor)
    VALUES (p_id, v_tenant, 'approve', p_actor);
    RETURN 'approved';
  END IF;
  PERFORM 1 FROM public.legal_document WHERE id = p_id;
  RETURN CASE WHEN FOUND THEN 'unchanged' ELSE 'missing' END;
END
$$
"""

REJECT = "public.reject_document(text, text)"
REJECT_SQL = """
CREATE FUNCTION public.reject_document(p_id text, p_actor text)
  RETURNS text
  LANGUAGE plpgsql VOLATILE SECURITY DEFINER
  SET search_path = pg_catalog, pg_temp
AS $$
DECLARE
  v_tenant public.legal_document.tenant_id%TYPE;
  v_url public.legal_document.source_url%TYPE;
BEGIN
  DELETE FROM public.legal_document
   WHERE id = p_id
  RETURNING tenant_id, source_url INTO v_tenant, v_url;
  IF NOT FOUND THEN
    RETURN NULL;
  END IF;
  INSERT INTO public.document_review_audit (document_id, tenant_id, action, actor)
  VALUES (p_id, v_tenant, 'reject', p_actor);
  RETURN v_url;
END
$$
"""

SEARCH = "public.search_document_ids(tsquery)"
SEARCH_SQL = """
CREATE FUNCTION public.search_document_ids(tsquery)
  RETURNS SETOF varchar
  LANGUAGE sql STABLE STRICT SECURITY DEFINER
  SET search_path = pg_catalog, pg_temp
AS $$
  SELECT id FROM public.legal_document WHERE search_vector @@ $1::tsquery
    AND (tenant_id IS NULL
         OR tenant_id = nullif(current_setting('app.current_tenant', true), ''))
$$
"""


def upgrade() -> None:
    """Create the audit table, the functions, then the policies on ``legal_document``."""
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute(AUDIT_SQL)
    op.execute("ALTER TABLE public.document_review_audit ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE public.document_review_audit FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY document_review_audit_select ON public.document_review_audit "
        f"FOR SELECT USING {READABLE}"
    )
    op.execute(f"REVOKE ALL ON public.document_review_audit FROM PUBLIC, {APP_ROLE}")
    # The app only reads. The two review functions write, so no row exists without a review.
    op.execute(f"GRANT SELECT ON public.document_review_audit TO {APP_ROLE}")
    op.execute(f"GRANT INSERT ON public.document_review_audit TO {AUTH_ROLE}")
    op.execute(
        f"GRANT SELECT, UPDATE (status, area), DELETE ON public.legal_document TO {AUTH_ROLE}"
    )
    for signature, sql in ((APPROVE, APPROVE_SQL), (REJECT, REJECT_SQL), (SEARCH, SEARCH_SQL)):
        op.execute(sql)
        op.execute(f"REVOKE EXECUTE ON FUNCTION {signature} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION {signature} TO {APP_ROLE}")
        op.execute(f"ALTER FUNCTION {signature} OWNER TO {AUTH_ROLE}")
    for name, rule in POLICIES.items():
        op.execute(f"CREATE POLICY {name} ON public.legal_document {rule}")
    op.execute("ALTER TABLE public.legal_document ENABLE ROW LEVEL SECURITY")


def downgrade() -> None:
    """Remove the policies, the functions and the audit table.

    Stops, and changes nothing, when the audit table holds rows.
    """
    op.execute("SET LOCAL lock_timeout = '5s'")
    # FORCE binds the owner too: lift it so the owner counts every row.
    op.execute("ALTER TABLE public.document_review_audit NO FORCE ROW LEVEL SECURITY")
    # Block new rows between the count and the drop.
    op.execute("LOCK TABLE public.document_review_audit IN ACCESS EXCLUSIVE MODE")
    if not context.is_offline_mode():
        rows = op.get_bind().execute(sa.text(AUDIT_ROWS_SQL)).scalar_one()
        if rows:
            raise RuntimeError(
                f"document_review_audit holds {rows} rows: export them, then purge, then retry"
            )
    op.execute("ALTER TABLE public.legal_document DISABLE ROW LEVEL SECURITY")
    for name in POLICIES:
        op.execute(f"DROP POLICY {name} ON public.legal_document")
    op.execute(f"SET LOCAL ROLE {AUTH_ROLE}")
    for signature in (APPROVE, REJECT, SEARCH):
        op.execute(f"DROP FUNCTION {signature}")
    op.execute("RESET ROLE")
    op.execute(
        f"REVOKE SELECT, UPDATE (status, area), DELETE ON public.legal_document FROM {AUTH_ROLE}"
    )
    op.execute("DROP TABLE public.document_review_audit")

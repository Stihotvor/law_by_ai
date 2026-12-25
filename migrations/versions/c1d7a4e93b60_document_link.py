"""document_link: links between laws, found in the document text

Derived data. The rows go with their document (ON DELETE CASCADE) and can be written
again from ``legal_document.content``, so the downgrade drops them.

The quotes hold document text. Row level security gives a link the rule of its document:
readable with the document, written only by the tenant of the document.

A background job works on the laws of all tenants. Two SECURITY DEFINER functions, owned by
``lawbyai_auth``, tell it which documents are laws and whose they are: ids only, no text.
The job then reads each document as its tenant.

Revision ID: c1d7a4e93b60
Revises: c7e2b95a4d18
Create Date: 2026-12-24 20:00:00.000000
"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c1d7a4e93b60"
down_revision: str | Sequence[str] | None = "c7e2b95a4d18"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Frozen literals: this revision must not change if the model changes.
APP_ROLE = "lawbyai_app"
AUTH_ROLE = "lawbyai_auth"
TENANT = "nullif(current_setting('app.current_tenant', true), '')"
# The same rules as the policies of legal_document (c9d4b72e15a8).
DOCUMENT = "SELECT 1 FROM public.legal_document d WHERE d.id = document_link.document_id"
READABLE = f"EXISTS ({DOCUMENT} AND (d.tenant_id IS NULL OR d.tenant_id = {TENANT}))"
WRITABLE = f"EXISTS ({DOCUMENT} AND d.tenant_id IS NOT DISTINCT FROM {TENANT})"
POLICIES = {
    "document_link_select": f"FOR SELECT USING ({READABLE})",
    "document_link_insert": f"FOR INSERT WITH CHECK ({WRITABLE})",
    "document_link_delete": f"FOR DELETE USING ({WRITABLE})",
}
TABLE_SQL = """
CREATE TABLE public.document_link (
  document_id  varchar(64)  NOT NULL,
  position     integer      NOT NULL,
  source_key   varchar(64)  NOT NULL,
  relationship varchar(16)  NOT NULL,
  target_key   varchar(64),
  target_law   varchar(32),
  reason       varchar(32),
  quote        varchar(300) NOT NULL,
  CONSTRAINT pk_document_link PRIMARY KEY (document_id, position),
  CONSTRAINT fk_document_link_document_id FOREIGN KEY (document_id)
    REFERENCES public.legal_document (id) ON DELETE CASCADE,
  CONSTRAINT ck_document_link_relationship
    CHECK (relationship IN ('CITES', 'AMENDS', 'REPEALS')),
  CONSTRAINT ck_document_link_target CHECK ((target_key IS NULL) = (reason IS NOT NULL)),
  CONSTRAINT ck_document_link_law CHECK ((target_key IS NULL) = (target_law IS NULL))
)
"""
CURRENT = "public.current_law_ids()"
CURRENT_SQL = """
CREATE FUNCTION public.current_law_ids()
  RETURNS TABLE (id varchar, eli text)
  LANGUAGE sql STABLE SECURITY DEFINER
  SET search_path = pg_catalog, pg_temp
AS $$
  SELECT DISTINCT ON (d.tenant_id, d.metadata ->> 'eli') d.id, d.metadata ->> 'eli'
    FROM public.legal_document d
   WHERE d.status = 'approved' AND d.metadata ->> 'eli' IS NOT NULL
   ORDER BY d.tenant_id, d.metadata ->> 'eli', d.last_updated DESC, d.id DESC
$$
"""
OWNER = "public.law_document_tenant(text)"
OWNER_SQL = """
CREATE FUNCTION public.law_document_tenant(p_id text)
  RETURNS TABLE (tenant_id varchar)
  LANGUAGE sql STABLE STRICT SECURITY DEFINER
  SET search_path = pg_catalog, pg_temp
AS $$
  SELECT d.tenant_id
    FROM public.legal_document d
   WHERE d.id = p_id AND d.status = 'approved' AND d.metadata ->> 'eli' IS NOT NULL
$$
"""


def upgrade() -> None:
    """Create the table with its index, grants and policies, then the two functions."""
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute(TABLE_SQL)
    op.execute("CREATE INDEX ix_document_link_target_law ON public.document_link (target_law)")
    op.execute("REVOKE ALL ON public.document_link FROM PUBLIC")
    op.execute(f"REVOKE ALL ON public.document_link FROM {APP_ROLE}")
    op.execute(f"GRANT SELECT, INSERT, DELETE ON public.document_link TO {APP_ROLE}")
    for name, rule in POLICIES.items():
        op.execute(f"CREATE POLICY {name} ON public.document_link {rule}")
    op.execute("ALTER TABLE public.document_link ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE public.document_link FORCE ROW LEVEL SECURITY")
    for signature, sql in ((CURRENT, CURRENT_SQL), (OWNER, OWNER_SQL)):
        op.execute(sql)
        op.execute(f"REVOKE EXECUTE ON FUNCTION {signature} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION {signature} TO {APP_ROLE}")
        op.execute(f"ALTER FUNCTION {signature} OWNER TO {AUTH_ROLE}")


def downgrade() -> None:
    """Drop the functions and the table (derived rows)."""
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute(f"SET LOCAL ROLE {AUTH_ROLE}")
    for signature in (CURRENT, OWNER):
        op.execute(f"DROP FUNCTION {signature}")
    op.execute("RESET ROLE")
    op.execute("DROP TABLE public.document_link")

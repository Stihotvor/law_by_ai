"""lookups for the document indexer, which works on the documents of every tenant

Row level security on ``legal_document`` hides the documents of other tenants from
``lawbyai_app``. The indexer must know which documents exist and which tenant they have, to
set that tenant for its work, and to tell a deleted document from a hidden one.

- ``document_ids_after(text, integer)``: ids of all documents above a value, in order.
- ``document_tenants(text[])``: id and tenant of each given document that exists.

Both are SECURITY DEFINER and return no text. The app role may also set the three facet
columns of ``chunk``, which copy the values of the document.

Revision ID: b61e0d7f4a25
Revises: d4c8a1e97f36
Create Date: 2026-12-25 03:40:00.000000
"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b61e0d7f4a25"
down_revision: str | Sequence[str] | None = "d4c8a1e97f36"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Frozen literals: this revision must not change if the model changes.
APP_ROLE = "lawbyai_app"
AUTH_ROLE = "lawbyai_auth"
FACETS = "area, jurisdiction, doc_type"

IDS = "public.document_ids_after(text, integer)"
IDS_SQL = """
CREATE FUNCTION public.document_ids_after(p_after text, p_limit integer)
  RETURNS SETOF varchar
  LANGUAGE sql STABLE STRICT SECURITY DEFINER
  SET search_path = pg_catalog, pg_temp
AS $$
  SELECT id FROM public.legal_document WHERE id > p_after ORDER BY id LIMIT p_limit
$$
"""

TENANTS = "public.document_tenants(text[])"
TENANTS_SQL = """
CREATE FUNCTION public.document_tenants(p_ids text[])
  RETURNS TABLE (document_id varchar, tenant varchar)
  LANGUAGE sql STABLE STRICT SECURITY DEFINER
  SET search_path = pg_catalog, pg_temp
AS $$
  SELECT id, tenant_id FROM public.legal_document WHERE id = ANY (p_ids)
$$
"""


def upgrade() -> None:
    """Create the two lookups and let the app role set the facets of a chunk."""
    for signature, sql in ((IDS, IDS_SQL), (TENANTS, TENANTS_SQL)):
        op.execute(sql)
        op.execute(f"REVOKE EXECUTE ON FUNCTION {signature} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION {signature} TO {APP_ROLE}")
        op.execute(f"ALTER FUNCTION {signature} OWNER TO {AUTH_ROLE}")
    op.execute(f"GRANT UPDATE ({FACETS}) ON public.chunk TO {APP_ROLE}")


def downgrade() -> None:
    """Remove the lookups and the grant."""
    op.execute(f"REVOKE UPDATE ({FACETS}) ON public.chunk FROM {APP_ROLE}")
    op.execute(f"SET LOCAL ROLE {AUTH_ROLE}")
    for signature in (IDS, TENANTS):
        op.execute(f"DROP FUNCTION {signature}")
    op.execute("RESET ROLE")

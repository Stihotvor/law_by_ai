"""chunk: row level security

The chunks hold the text of a document. Row level security gives a chunk the rule of its
document, as for ``document_link``: readable with the document, written only by the tenant
of the document. The cascade from ``legal_document`` is not subject to it.

No index is at risk: chunks are read by ``document_id``, never matched with ``@@``.

Revision ID: f2c9a7d41e60
Revises: a4f7e2c91b38
Create Date: 2026-12-25 04:10:00.000000
"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "f2c9a7d41e60"
down_revision: str | Sequence[str] | None = "a4f7e2c91b38"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Frozen literals: this revision must not change if the model changes.
TENANT = "nullif(current_setting('app.current_tenant', true), '')"
# The same rules as the policies of legal_document (c9d4b72e15a8).
DOCUMENT = "SELECT 1 FROM public.legal_document d WHERE d.id = chunk.document_id"
READABLE = f"EXISTS ({DOCUMENT} AND (d.tenant_id IS NULL OR d.tenant_id = {TENANT}))"
WRITABLE = f"EXISTS ({DOCUMENT} AND d.tenant_id IS NOT DISTINCT FROM {TENANT})"
POLICIES = {
    "chunk_select": f"FOR SELECT USING ({READABLE})",
    "chunk_insert": f"FOR INSERT WITH CHECK ({WRITABLE})",
    "chunk_update": f"FOR UPDATE USING ({WRITABLE}) WITH CHECK ({WRITABLE})",
    "chunk_delete": f"FOR DELETE USING ({WRITABLE})",
}


def upgrade() -> None:
    """Create the policies, then turn row level security on, for the owner too."""
    op.execute("SET LOCAL lock_timeout = '5s'")
    for name, rule in POLICIES.items():
        op.execute(f"CREATE POLICY {name} ON public.chunk {rule}")
    op.execute("ALTER TABLE public.chunk ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE public.chunk FORCE ROW LEVEL SECURITY")


def downgrade() -> None:
    """Turn row level security off and drop the policies."""
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute("ALTER TABLE public.chunk NO FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE public.chunk DISABLE ROW LEVEL SECURITY")
    for name in POLICIES:
        op.execute(f"DROP POLICY {name} ON public.chunk")

"""graph_sync: a change of an approved law also queues its other copies

The sync finds the laws of a document through the graph. A tenant law has no graph data
(ADR-0020), so after a delete or a reject nothing led to the older copy of the same law,
and that copy had no links. The trigger now queues the approved copies of the same tenant
and ELI id too.

The function still runs as the role that changes the document. Row level security lets that
role read the copies, because they have the tenant of the changed row.

Revision ID: e8a4b17c3f20
Revises: c5f0a82d9b17
Create Date: 2026-12-27 18:30:00.000000
"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e8a4b17c3f20"
down_revision: str | Sequence[str] | None = "c5f0a82d9b17"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Frozen literals: this revision must not change if the model changes.
FUNCTION_SQL = """
CREATE OR REPLACE FUNCTION public.queue_graph_sync() RETURNS trigger
  LANGUAGE plpgsql
  SET search_path = pg_catalog, pg_temp
AS $$
BEGIN
  INSERT INTO public.graph_sync AS q (document_id)
  VALUES (CASE WHEN TG_OP = 'DELETE' THEN OLD.id ELSE NEW.id END)
  ON CONFLICT (document_id) DO UPDATE
    SET version = q.version + 1, queued_at = now(), attempts = 0,
        last_attempt_at = NULL, last_error = NULL;
{copies}  RETURN NULL;
END
$$
"""
COPIES_SQL = """  IF TG_OP <> 'INSERT' THEN
    IF OLD.status = 'approved' AND OLD.metadata ->> 'eli' IS NOT NULL THEN
      INSERT INTO public.graph_sync AS q (document_id)
      SELECT d.id
        FROM public.legal_document d
       WHERE d.status = 'approved' AND d.metadata ->> 'eli' = OLD.metadata ->> 'eli'
         AND d.tenant_id IS NOT DISTINCT FROM OLD.tenant_id AND d.id <> OLD.id
       ORDER BY d.id
      ON CONFLICT (document_id) DO UPDATE
        SET version = q.version + 1, queued_at = now(), attempts = 0,
            last_attempt_at = NULL, last_error = NULL;
    END IF;
  END IF;
"""


def upgrade() -> None:
    """Replace the trigger function."""
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute(FUNCTION_SQL.format(copies=COPIES_SQL))


def downgrade() -> None:
    """Restore the function that queues the changed document only."""
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute(FUNCTION_SQL.format(copies=""))

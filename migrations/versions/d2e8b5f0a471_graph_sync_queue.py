"""graph_sync: queue of documents whose graph data must be brought up to date

A trigger on ``legal_document`` writes the queue in the transaction of the change. So a
reject, a delete, an approve or an edit of an approved law can never be lost, also when
Memgraph or the broker is down. ``ix_legal_document_eli`` finds the copies of one law.

The upgrade queues the approved laws that exist. The downgrade drops the queue; a rebuild
of the graph replaces it.

Revision ID: d2e8b5f0a471
Revises: c1d7a4e93b60
Create Date: 2026-12-24 21:00:00.000000
"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d2e8b5f0a471"
down_revision: str | Sequence[str] | None = "c1d7a4e93b60"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Frozen literals: this revision must not change if the model changes.
APP_ROLE = "lawbyai_app"
TABLE_SQL = """
CREATE TABLE public.graph_sync (
  document_id     varchar(64)  NOT NULL,
  version         bigint       NOT NULL DEFAULT 1,
  queued_at       timestamptz  NOT NULL DEFAULT now(),
  attempts        integer      NOT NULL DEFAULT 0,
  last_attempt_at timestamptz,
  last_error      varchar(128),
  CONSTRAINT pk_graph_sync PRIMARY KEY (document_id)
)
"""
# SECURITY INVOKER: the role that changes the document also has the queue grants.
FUNCTION_SQL = """
CREATE FUNCTION public.queue_graph_sync() RETURNS trigger
  LANGUAGE plpgsql
  SET search_path = pg_catalog, pg_temp
AS $$
BEGIN
  INSERT INTO public.graph_sync AS q (document_id)
  VALUES (CASE WHEN TG_OP = 'DELETE' THEN OLD.id ELSE NEW.id END)
  ON CONFLICT (document_id) DO UPDATE
    SET version = q.version + 1, queued_at = now(), attempts = 0,
        last_attempt_at = NULL, last_error = NULL;
  RETURN NULL;
END
$$
"""
TRIGGERS_SQL = (
    """
    CREATE TRIGGER legal_document_graph_insert AFTER INSERT ON public.legal_document
    FOR EACH ROW WHEN (NEW.status = 'approved')
    EXECUTE FUNCTION public.queue_graph_sync()
    """,
    """
    CREATE TRIGGER legal_document_graph_update
    AFTER UPDATE OF status, content, metadata, tenant_id, last_updated
    ON public.legal_document
    FOR EACH ROW WHEN (NEW.status = 'approved' OR OLD.status = 'approved')
    EXECUTE FUNCTION public.queue_graph_sync()
    """,
    """
    CREATE TRIGGER legal_document_graph_delete AFTER DELETE ON public.legal_document
    FOR EACH ROW EXECUTE FUNCTION public.queue_graph_sync()
    """,
)


def upgrade() -> None:
    """Create the queue, its triggers and the ELI index; queue the approved laws."""
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute(TABLE_SQL)
    op.execute("REVOKE ALL ON public.graph_sync FROM PUBLIC")
    op.execute(f"REVOKE ALL ON public.graph_sync FROM {APP_ROLE}")
    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON public.graph_sync TO {APP_ROLE}")
    op.execute(FUNCTION_SQL)
    op.execute("REVOKE EXECUTE ON FUNCTION public.queue_graph_sync() FROM PUBLIC")
    for statement in TRIGGERS_SQL:
        op.execute(statement)
    op.execute(
        "CREATE INDEX ix_legal_document_eli ON public.legal_document "
        "((metadata ->> 'eli')) WHERE status = 'approved'"
    )
    op.execute(
        "INSERT INTO public.graph_sync (document_id) SELECT id FROM public.legal_document "
        "WHERE status = 'approved' AND metadata ->> 'eli' IS NOT NULL"
    )


def downgrade() -> None:
    """Drop the index, the triggers, the function and the queue."""
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute("DROP INDEX public.ix_legal_document_eli")
    for name in ("insert", "update", "delete"):
        op.execute(f"DROP TRIGGER legal_document_graph_{name} ON public.legal_document")
    op.execute("DROP FUNCTION public.queue_graph_sync()")
    op.execute("DROP TABLE public.graph_sync")

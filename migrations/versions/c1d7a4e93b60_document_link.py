"""document_link: links between laws, found in the document text

Derived data. The rows go with their document (ON DELETE CASCADE) and can be written
again from ``legal_document.content``, so the downgrade drops them.

The table has no ``tenant_id`` and no RLS, like ``legal_document``. Only background
jobs read it.

Revision ID: c1d7a4e93b60
Revises: f3b8c1d52a47
Create Date: 2026-12-24 20:00:00.000000
"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c1d7a4e93b60"
down_revision: str | Sequence[str] | None = "f3b8c1d52a47"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Frozen literals: this revision must not change if the model changes.
APP_ROLE = "lawbyai_app"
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


def upgrade() -> None:
    """Create the table, its index and the grants of the app role."""
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute(TABLE_SQL)
    op.execute("CREATE INDEX ix_document_link_target_law ON public.document_link (target_law)")
    op.execute("REVOKE ALL ON public.document_link FROM PUBLIC")
    op.execute(f"REVOKE ALL ON public.document_link FROM {APP_ROLE}")
    op.execute(f"GRANT SELECT, INSERT, DELETE ON public.document_link TO {APP_ROLE}")


def downgrade() -> None:
    """Drop the table (derived rows)."""
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute("DROP TABLE public.document_link")

"""legal_document.search_vector: base forms of title and content, with a GIN index

Adds the column, fills existing rows and creates the index. ``migrations/env.py``
runs the upgrade in one transaction, so the table stays locked until the end.
The fill calls ``core.polish_text``: a later change of the reduction rules needs
a new migration that fills the column again.
This revision imports ``search_vector`` and ``terms_of`` from
``plugins.relational_db.search``, so both signatures must stay compatible with it.

Offline mode (``--sql``) emits the column and the index only.

Revision ID: f3b8c1d52a47
Revises: 21c909dd73e4
Create Date: 2026-12-24 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import context, op
from sqlalchemy.dialects.postgresql import TSVECTOR

from plugins.relational_db.search import search_vector, terms_of

# revision identifiers, used by Alembic.
revision: str = "f3b8c1d52a47"
down_revision: str | Sequence[str] | None = "21c909dd73e4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


TABLE = "legal_document"
COLUMN = "search_vector"
INDEX = "ix_legal_document_search_vector"
# A frozen description, not the ORM model, so that later model changes do not break this.
DOCUMENTS = sa.table(
    TABLE,
    sa.column("id", sa.String),
    sa.column("title", sa.String),
    sa.column("content", sa.String),
    sa.column(COLUMN, TSVECTOR),
)


def _fill() -> None:
    """Fill one row at a time: the ``init`` service has 128 MB."""
    conn = op.get_bind()
    ids = conn.execute(sa.select(DOCUMENTS.c.id)).scalars().all()
    for doc_id in ids:
        where = DOCUMENTS.c.id == doc_id
        row = conn.execute(sa.select(DOCUMENTS.c.title, DOCUMENTS.c.content).where(where)).one()
        vector = search_vector(*terms_of(row.title, row.content))
        conn.execute(sa.update(DOCUMENTS).where(where).values({COLUMN: vector}))


def upgrade() -> None:
    """Add the column, fill existing rows, then create the index."""
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.add_column(TABLE, sa.Column(COLUMN, TSVECTOR, nullable=True))
    if context.is_offline_mode():
        op.execute("-- Existing rows are not filled in offline mode.")
    else:
        _fill()
    op.create_index(INDEX, TABLE, [COLUMN], postgresql_using="gin")


def downgrade() -> None:
    """Drop the index, then the column."""
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.drop_index(INDEX, table_name=TABLE)
    op.drop_column(TABLE, COLUMN)

"""law_version.search_vector: base forms of the location and text of an article

Adds the column and fills the rows that have a text. No other column changes. The existing
grants cover it: the app role still only reads and adds rows. The fill calls
``core.polish_text``: a later change of the reduction rules needs a new migration that fills
the column again. This revision imports ``search_vector`` and ``terms_of`` from
``plugins.relational_db.search``, so both signatures must stay compatible with it.

Stop the worker first: an old worker adds rows with no vector.

Offline mode (``--sql``) emits the column only.

Revision ID: a6c3e9f1b5d8
Revises: f1b4c8d2a6e9
Create Date: 2026-12-31 14:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import context, op
from sqlalchemy.dialects.postgresql import TSVECTOR

from plugins.relational_db.search import search_vector, terms_of

# revision identifiers, used by Alembic.
revision: str = "a6c3e9f1b5d8"
down_revision: str | Sequence[str] | None = "f1b4c8d2a6e9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "law_version"
COLUMN = "search_vector"
# A frozen description, not the ORM model, so that later model changes do not break this.
VERSIONS = sa.table(
    TABLE,
    sa.column("law_key", sa.String),
    sa.column("recorded_at", sa.DateTime(timezone=True)),
    sa.column("article", sa.String),
    sa.column("position", sa.Integer),
    sa.column("location", sa.String),
    sa.column("content", sa.String),
    sa.column(COLUMN, TSVECTOR),
)
KEY = (VERSIONS.c.law_key, VERSIONS.c.recorded_at, VERSIONS.c.article, VERSIONS.c.position)


def _fill() -> None:
    """Fill one row at a time: the ``init`` service has 128 MB."""
    conn = op.get_bind()
    keys = conn.execute(sa.select(*KEY).where(VERSIONS.c.content.is_not(None))).all()
    for key in keys:
        where = sa.and_(*(column == value for column, value in zip(KEY, key, strict=True)))
        row = conn.execute(sa.select(VERSIONS.c.location, VERSIONS.c.content).where(where)).one()
        vector = search_vector(*terms_of(row.location, row.content))
        conn.execute(sa.update(VERSIONS).where(where).values({COLUMN: vector}))


def upgrade() -> None:
    """Add the column, then fill the stored rows."""
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.add_column(TABLE, sa.Column(COLUMN, TSVECTOR, nullable=True))
    if context.is_offline_mode():
        op.execute("-- Existing rows are not filled in offline mode.")
    else:
        _fill()


def downgrade() -> None:
    """Drop the column."""
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.drop_column(TABLE, COLUMN)

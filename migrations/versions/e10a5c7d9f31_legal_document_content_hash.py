"""legal_document.content_hash: hash of the text, to skip unchanged fetches

Adds the nullable column and fills it for existing rows, one row at a time (the
``init`` service has 256 MB). NULL means unknown: the next fetch of that row counts
as a change. The hash function is a frozen copy of ``core.content_hash``: a change of
its rules needs a new revision that fills the column again.

Offline mode (``--sql``) adds the column only.

Revision ID: e10a5c7d9f31
Revises: d3f18a7c4b20
Create Date: 2026-12-24 22:00:00.000000
"""

import hashlib
import re
from collections.abc import Sequence
from unicodedata import normalize

import sqlalchemy as sa
from alembic import context, op

# revision identifiers, used by Alembic.
revision: str = "e10a5c7d9f31"
down_revision: str | Sequence[str] | None = "d3f18a7c4b20"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "legal_document"
COLUMN = "content_hash"
_WORD = re.compile(r"\S+")


def frozen_content_hash(text: str) -> str:
    """Frozen copy of ``core.content_hash.content_hash``. Do not edit."""
    digest = hashlib.sha256()
    for word in _WORD.finditer(text):
        digest.update(normalize("NFC", word.group()).encode("utf-8", "surrogatepass"))
        digest.update(b" ")
    return digest.hexdigest()


def _fill() -> None:
    conn = op.get_bind()
    select_text = sa.text("SELECT content FROM public.legal_document WHERE id = :id")
    update = sa.text("UPDATE public.legal_document SET content_hash = :hash WHERE id = :id")
    for doc_id in conn.execute(sa.text("SELECT id FROM public.legal_document")).scalars().all():
        content = conn.execute(select_text, {"id": doc_id}).scalar_one()
        conn.execute(update, {"id": doc_id, "hash": frozen_content_hash(content)})


def upgrade() -> None:
    """Add the column and fill existing rows."""
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.add_column(TABLE, sa.Column(COLUMN, sa.String(64), nullable=True))
    if context.is_offline_mode():
        op.execute("-- Existing rows are not filled in offline mode.")
    else:
        _fill()


def downgrade() -> None:
    """Drop the column. The hash can be computed again from the text."""
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.drop_column(TABLE, COLUMN)

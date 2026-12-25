"""legal_document: one row per tenant and normalized source URL

Adds ``source_url_norm`` (NOT NULL) and the unique index
``uq_legal_document_source_url_norm_tenant``. Before the index is built, the
duplicates that older fetches made are moved out of ``legal_document``.

Rows that are removed. Rows are grouped by ``tenant_id`` (shared rows, with a NULL
tenant, are one group) and the normalized URL. In each group the row with the
newest ``last_updated`` stays (the highest ``id`` if two are equal) and is not
changed. Every other row of the group is copied in full to
``legal_document_duplicate``, with the id of the kept row, and then deleted.
Rows with an empty URL are never grouped. ``lawbyai_app`` gets no grant on the
archive.

The chunks and links of a removed row go with it (cascade), and the trigger on
``legal_document`` queues it for the graph sync. A migration cannot reach Qdrant: the task
``backfill_document_vectors`` removes the vectors, at night or when started by hand.

The downgrade puts the archived rows back with their old ids, then drops the
archive, the index and the column. The rows come back as not processed, because
their chunks are gone, so the same task indexes them again.

The URL form comes from the frozen copy in revision ``a8d3f6b21c09``. A change of
the rules in ``core.source_url`` needs a new revision that fills both columns again.

Lock: the table stays locked until the end; ``lock_timeout`` of 5 s fails fast.
Offline mode (``--sql``) cannot fill the column or find duplicates, so its script
works on an empty table only and stops at ``SET NOT NULL`` on any other.

Revision ID: d3f18a7c4b20
Revises: c9e1f4a7d230
Create Date: 2026-12-24 18:00:00.000000
"""

import logging
from collections.abc import Callable, Sequence

import sqlalchemy as sa
from alembic import context, op
from sqlalchemy.dialects.postgresql import JSONB, TIMESTAMP, TSVECTOR

# revision identifiers, used by Alembic.
revision: str = "d3f18a7c4b20"
down_revision: str | Sequence[str] | None = "c9e1f4a7d230"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_log = logging.getLogger("alembic.runtime.migration")

TABLE = "legal_document"
ARCHIVE = "legal_document_duplicate"
COLUMN = "source_url_norm"
INDEX = "uq_legal_document_source_url_norm_tenant"
NORMALIZER_REVISION = "a8d3f6b21c09"
# Rows per backfill step; the ``init`` service has 256 MB.
BATCH = 1000
# Frozen: the columns of legal_document at the previous revision.
COPIED = (
    "id, title, content, source, source_url, last_updated, metadata, is_processed, "
    "tenant_id, status, doc_type, jurisdiction, area, search_vector"
)
SELECT_BATCH_SQL = (
    f"SELECT id, source_url FROM public.{TABLE} WHERE {COLUMN} IS NULL ORDER BY id LIMIT {BATCH}"  # noqa: S608
)
UPDATE_SQL = f"UPDATE public.{TABLE} SET {COLUMN} = :norm WHERE id = :id"  # noqa: S608
ARCHIVE_SQL = f"""
    WITH ranked AS (
        SELECT id, first_value(id) OVER newest AS kept, row_number() OVER newest AS place
        FROM public.{TABLE}
        WHERE {COLUMN} <> ''
        WINDOW newest AS (
            PARTITION BY {COLUMN}, tenant_id ORDER BY last_updated DESC, id DESC
        )
    ), extra AS (
        SELECT id, kept FROM ranked WHERE place > 1
    )
    INSERT INTO public.{ARCHIVE} ({COPIED}, kept_document_id, archived_at)
    SELECT {", ".join("d." + name.strip() for name in COPIED.split(","))}, e.kept, now()
    FROM public.{TABLE} d JOIN extra e ON e.id = d.id
"""  # noqa: S608
DELETE_SQL = f"DELETE FROM public.{TABLE} d USING public.{ARCHIVE} a WHERE a.id = d.id"  # noqa: S608
# The chunks of these rows are gone, so they must be indexed again.
RESTORE_SQL = f"""
    INSERT INTO public.{TABLE} ({COPIED})
    SELECT {COPIED.replace("is_processed", "false")} FROM public.{ARCHIVE}
"""  # noqa: S608


def _normalizer() -> Callable[[str], str]:
    """The frozen ``normalize_source_url`` copy of the reject audit revision."""
    script = context.script.get_revision(NORMALIZER_REVISION)
    if script is None:
        raise RuntimeError(f"revision {NORMALIZER_REVISION} is missing")
    return script.module.frozen_normalize_source_url


def _fill() -> None:
    normalize = _normalizer()
    conn = op.get_bind()
    while rows := conn.execute(sa.text(SELECT_BATCH_SQL)).all():
        conn.execute(
            sa.text(UPDATE_SQL), [{"id": r.id, "norm": normalize(r.source_url)} for r in rows]
        )


def _move_duplicates() -> None:
    conn = op.get_bind()
    archived = conn.execute(sa.text(ARCHIVE_SQL)).rowcount
    deleted = conn.execute(sa.text(DELETE_SQL)).rowcount
    if archived != deleted:
        raise RuntimeError(f"archived {archived} duplicate rows but deleted {deleted}")
    _log.info("%s: moved %s duplicate rows to %s", TABLE, archived, ARCHIVE)


def _create_archive() -> None:
    op.create_table(
        ARCHIVE,
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("title", sa.String(512), nullable=False),
        sa.Column("content", sa.String(), nullable=False),
        sa.Column("source", sa.String(256), nullable=False),
        sa.Column("source_url", sa.String(1024), nullable=False),
        sa.Column("last_updated", TIMESTAMP(timezone=True), nullable=False),
        sa.Column("metadata", JSONB, nullable=True),
        sa.Column("is_processed", sa.Boolean(), nullable=False),
        sa.Column("tenant_id", sa.String(64), nullable=True),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("doc_type", sa.String(128), nullable=True),
        sa.Column("jurisdiction", sa.String(16), nullable=True),
        sa.Column("area", sa.String(32), nullable=True),
        sa.Column("search_vector", TSVECTOR, nullable=True),
        sa.Column("kept_document_id", sa.String(64), nullable=False),
        sa.Column("archived_at", TIMESTAMP(timezone=True), nullable=False),
    )


def upgrade() -> None:
    """Fill the normalized URL, archive the duplicates, then build the unique index."""
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.add_column(TABLE, sa.Column(COLUMN, sa.String(1024), nullable=True))
    _create_archive()
    if context.is_offline_mode():
        op.execute("-- Rows are not filled or merged in offline mode.")
    else:
        _fill()
        _move_duplicates()
    op.alter_column(TABLE, COLUMN, existing_type=sa.String(1024), nullable=False)
    op.create_index(
        INDEX,
        TABLE,
        [COLUMN, "tenant_id"],
        unique=True,
        postgresql_nulls_not_distinct=True,
        postgresql_where=sa.text(f"{COLUMN} <> ''"),
    )


def downgrade() -> None:
    """Drop the index and the column, and put the archived rows back."""
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.drop_index(INDEX, table_name=TABLE)
    op.drop_column(TABLE, COLUMN)
    op.execute(RESTORE_SQL)
    op.drop_table(ARCHIVE)

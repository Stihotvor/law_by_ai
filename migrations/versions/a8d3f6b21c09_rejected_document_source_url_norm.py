"""rejected_document.source_url_norm: stored normalized source URL

Adds ``source_url_norm`` (VARCHAR(1024), NOT NULL) and the index
``ix_rejected_document_source_url_norm``. The raw ``source_url`` and its index
stay: the audit keeps the raw URL. The upgrade backfills old rows in Python with
a frozen copy of ``core.source_url.normalize_source_url`` (a SQL ``UPDATE``
cannot call it). The migration needs UPDATE on the audit table, which only the
owner role (``lawbyai_owner``) has: ``lawbyai_app`` is append-only.
No GRANT is added here (table grants cover the new column).

Lock: ``ADD COLUMN`` (no default), ``SET NOT NULL`` and ``CREATE INDEX`` take locks
on ``rejected_document`` for the duration of the backfill and the index build. The
table is small; ``lock_timeout`` of 5 s makes the migration fail fast.

The downgrade drops the index and the column. No data is lost.

Revision ID: a8d3f6b21c09
Revises: e5a3c91d7b24
Create Date: 2026-12-01 10:00:00.000000
"""

import re
from collections.abc import Sequence
from urllib.parse import SplitResult, urlsplit

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a8d3f6b21c09"
down_revision: str | Sequence[str] | None = "e5a3c91d7b24"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


# Literals are frozen so this revision does not change with the models.
OWNER_ROLE = "lawbyai_owner"
TABLE = "rejected_document"
COLUMN = "source_url_norm"
INDEX = "ix_rejected_document_source_url_norm"
SELECT_SQL = "SELECT id, source_url FROM public.rejected_document"
UPDATE_SQL = "UPDATE public.rejected_document SET source_url_norm = :norm WHERE id = :id"
NULL_COUNT_SQL = "SELECT count(*) FROM public.rejected_document WHERE source_url_norm IS NULL"
UPDATE_PRIV_SQL = "SELECT has_table_privilege(current_user, 'public.rejected_document', 'UPDATE')"
CURRENT_USER_SQL = "SELECT current_user"

# --- Frozen copy of core.source_url.normalize_source_url (stdlib only) -------------
# Do not edit. A rule change needs a new revision with a new copy. The drift test
# runs this copy and the live function over the same corpus.

_DEFAULT_PORTS: dict[str, int] = {"http": 80, "https": 443}
_TRACKING_KEYS: frozenset[str] = frozenset({"fbclid", "gclid", "mc_cid", "mc_eid"})
_PERCENT_TRIPLET = re.compile(r"%[0-9a-fA-F]{2}")
_ASCII_LOWER = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")


def _upper_percent(text: str) -> str:
    return _PERCENT_TRIPLET.sub(lambda m: m.group(0).upper(), text)


def _is_tracking(segment: str) -> bool:
    key = segment.partition("=")[0]
    return key.startswith("utm_") or key in _TRACKING_KEYS


def _normalize_query(query: str) -> str:
    segments = [s for s in _upper_percent(query).split("&") if not _is_tracking(s)]
    return "&".join(sorted(segments)) if query else ""


def _normalize_netloc(parts: SplitResult, port: int | None) -> str:
    userinfo, at, hostport = parts.netloc.rpartition("@")
    hostport = hostport.translate(_ASCII_LOWER)
    if port is not None and port == _DEFAULT_PORTS.get(parts.scheme):
        hostport = hostport.rpartition(":")[0]
    return userinfo + at + hostport


def _strip_trailing(path: str) -> str:
    """Drop trailing slashes and whitespace in one linear pass (no regex, no backtracking)."""
    end = len(path)
    while end > 0 and (path[end - 1] == "/" or path[end - 1].isspace()):
        end -= 1
    return path[:end]


def _normalize_valid(parts: SplitResult, port: int | None) -> str:
    query = _normalize_query(parts.query)
    # Whitespace before a retained query is part of the path; with no query it is trailing.
    path = parts.path.rstrip("/") if query else _strip_trailing(parts.path)
    scheme = parts.scheme.translate(_ASCII_LOWER)
    result = f"{scheme}://{_normalize_netloc(parts, port)}{_upper_percent(path)}"
    return f"{result}?{query}" if query else result


def _normalize_once(url: str) -> str:
    """One pass: the normalized form of ``url``, or the trimmed input if invalid."""
    trimmed = url.strip()
    try:
        parts = urlsplit(trimmed)
        port = parts.port
        host = parts.hostname
    except ValueError:
        return trimmed
    if not parts.scheme or not host:
        return trimmed
    return _normalize_valid(parts, port)


def frozen_normalize_source_url(url: str) -> str:
    """Return the normalized form of ``url``, or the trimmed input if invalid."""
    cur = url.strip()
    # Dropping a slash, fragment or tracking key can expose more to drop. Each pass never
    # lengthens the string and a changing pass shortens it, so len(cur) + 1 passes always converge.
    for _ in range(len(cur) + 1):
        nxt = _normalize_once(cur)
        if nxt == cur:
            break
        cur = nxt
    return cur


# --- End of frozen copy -------------------------------------------------------------


def _check_owner() -> None:
    """Raise RuntimeError unless the current role may UPDATE the audit table."""
    bind = op.get_bind()
    if not bind.execute(sa.text(UPDATE_PRIV_SQL)).scalar_one():
        user = bind.execute(sa.text(CURRENT_USER_SQL)).scalar_one()
        raise RuntimeError(
            f"source_url_norm migration needs UPDATE on rejected_document; {user} has none. "
            f"Run it as the owner role {OWNER_ROLE} (lawbyai_app is append-only)"
        )


def _backfill() -> None:
    """Compute source_url_norm for every row; raise if a NULL remains."""
    bind = op.get_bind()
    rows = bind.execute(sa.text(SELECT_SQL)).all()
    params = [{"id": row[0], "norm": frozen_normalize_source_url(row[1])} for row in rows]
    if params:
        bind.execute(sa.text(UPDATE_SQL), params)
    left = bind.execute(sa.text(NULL_COUNT_SQL)).scalar_one()
    if left:
        raise RuntimeError(f"{TABLE}: {left} rows still have a NULL {COLUMN} after the backfill")


def upgrade() -> None:
    """Upgrade schema: add the column, backfill it, make it NOT NULL, index it."""
    _check_owner()
    # Fail fast instead of queueing behind long transactions on rejected_document.
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.add_column(TABLE, sa.Column(COLUMN, sa.String(1024), nullable=True))
    _backfill()
    op.alter_column(TABLE, COLUMN, existing_type=sa.String(1024), nullable=False)
    op.create_index(INDEX, TABLE, [COLUMN])


def downgrade() -> None:
    """Downgrade schema: drop the index and the column. The raw source_url stays."""
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.drop_index(INDEX, table_name=TABLE)
    op.drop_column(TABLE, COLUMN)

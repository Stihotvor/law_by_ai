"""law_version: article versions of shared public law (ADR-0020)

Public law only, so there is no tenant and no row level security. The app role can read
and add rows, not change or delete them: a correction is a new build. The downgrade drops
the table; the indexing job can build the rows again.

Revision ID: c5f0a82d9b17
Revises: b3e9d5a17c62
Create Date: 2026-12-27 17:00:00.000000
"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c5f0a82d9b17"
down_revision: str | Sequence[str] | None = "b3e9d5a17c62"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Frozen literals: this revision must not change if the model changes.
APP_ROLE = "lawbyai_app"
TABLE_SQL = """
CREATE TABLE public.law_version (
  law_key     varchar(32)  NOT NULL,
  recorded_at timestamptz  NOT NULL,
  article     varchar(16)  NOT NULL,
  position    integer      NOT NULL,
  valid_from  date         NOT NULL,
  valid_to    date,
  known_until date         NOT NULL,
  content     text,
  status      varchar(16)  NOT NULL,
  source      text         NOT NULL,
  start_basis varchar(16)  NOT NULL,
  CONSTRAINT pk_law_version PRIMARY KEY (law_key, recorded_at, article, position),
  CONSTRAINT ck_law_version_position CHECK (position >= 0),
  CONSTRAINT ck_law_version_interval CHECK (valid_to > valid_from),
  CONSTRAINT ck_law_version_status CHECK (status IN ('verified', 'unverified', 'review')),
  CONSTRAINT ck_law_version_start_basis
    CHECK (start_basis IN ('unknown', 'parsed', 'checked'))
)
"""


def upgrade() -> None:
    """Create the table and grant the app role SELECT and INSERT."""
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute(TABLE_SQL)
    op.execute("REVOKE ALL ON public.law_version FROM PUBLIC")
    op.execute(f"REVOKE ALL ON public.law_version FROM {APP_ROLE}")
    op.execute(f"GRANT SELECT, INSERT ON public.law_version TO {APP_ROLE}")


def downgrade() -> None:
    """Drop the table."""
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute("DROP TABLE public.law_version")

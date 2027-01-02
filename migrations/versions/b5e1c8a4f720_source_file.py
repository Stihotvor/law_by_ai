"""source_file: the index of the saved official source files

Revision ID: b5e1c8a4f720
Revises: a4c9e2d7b513
Create Date: 2027-01-02 12:30:00.000000
"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b5e1c8a4f720"
down_revision: str | Sequence[str] | None = "a4c9e2d7b513"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Frozen literals: this revision must not change if the model changes.
APP_ROLE = "lawbyai_app"
TABLE_SQL = """
CREATE TABLE public.source_file (
  address     varchar(256) NOT NULL,
  received_at timestamptz  NOT NULL DEFAULT clock_timestamp(),
  sha256      varchar(64)  NOT NULL,
  size        bigint       NOT NULL,
  changed     varchar(32)  NOT NULL DEFAULT '',
  CONSTRAINT pk_source_file PRIMARY KEY (address, received_at),
  CONSTRAINT ck_source_file_sha256 CHECK (sha256 ~ '^[0-9a-f]{64}$'),
  CONSTRAINT ck_source_file_size CHECK (size >= 0)
)
"""


def upgrade() -> None:
    """Create the table; the app role only reads and inserts."""
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute(TABLE_SQL)
    op.execute("REVOKE ALL ON public.source_file FROM PUBLIC")
    op.execute(f"REVOKE ALL ON public.source_file FROM {APP_ROLE}")
    op.execute(f"GRANT SELECT, INSERT ON public.source_file TO {APP_ROLE}")


def downgrade() -> None:
    """Drop the table."""
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute("DROP TABLE public.source_file")

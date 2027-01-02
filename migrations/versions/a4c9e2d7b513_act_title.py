"""act_title: titles and official files of linked acts

Revision ID: a4c9e2d7b513
Revises: b9d4f7a1c2e6
Create Date: 2027-01-02 00:00:00.000000
"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a4c9e2d7b513"
down_revision: str | Sequence[str] | None = "b9d4f7a1c2e6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Frozen literals: this revision must not change if the model changes.
APP_ROLE = "lawbyai_app"
TABLE_SQL = """
CREATE TABLE public.act_title (
  law_key    varchar(32) NOT NULL,
  title      text,
  text_html  boolean     NOT NULL DEFAULT false,
  text_pdf   boolean     NOT NULL DEFAULT false,
  checked_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT pk_act_title PRIMARY KEY (law_key),
  CONSTRAINT ck_act_title_law_key CHECK (law_key ~ '^[A-Z]{2,10}/[0-9]{4}/[0-9]{1,6}$')
)
"""


def upgrade() -> None:
    """Create the table; the app role reads, inserts and updates it."""
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute(TABLE_SQL)
    op.execute("REVOKE ALL ON public.act_title FROM PUBLIC")
    op.execute(f"REVOKE ALL ON public.act_title FROM {APP_ROLE}")
    op.execute(f"GRANT SELECT, INSERT, UPDATE ON public.act_title TO {APP_ROLE}")


def downgrade() -> None:
    """Drop the table."""
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute("DROP TABLE public.act_title")

"""failed_tasks: record a failed ``fetch_web_page`` too

``ck_failed_tasks_task_name`` accepts a third task name. No row changes. The downgrade
keeps rows that hold the new name: it adds the old check as ``NOT VALID``, so it binds
new rows only.

Revision ID: c8d4a2f6e195
Revises: a6c3e9f1b5d8
Create Date: 2026-12-31 16:00:00.000000
"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c8d4a2f6e195"
down_revision: str | Sequence[str] | None = "a6c3e9f1b5d8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Frozen literals: this revision must not change if the model changes.
_DROP = "ALTER TABLE public.failed_tasks DROP CONSTRAINT ck_failed_tasks_task_name"
_ADD = "ALTER TABLE public.failed_tasks ADD CONSTRAINT ck_failed_tasks_task_name CHECK "


def upgrade() -> None:
    op.execute(_DROP)
    op.execute(_ADD + "(task_name IN ('fetch_document', 'index_document', 'fetch_web_page'))")


def downgrade() -> None:
    op.execute(_DROP)
    op.execute(_ADD + "(task_name IN ('fetch_document', 'index_document')) NOT VALID")

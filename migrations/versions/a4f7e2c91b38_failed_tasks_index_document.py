"""failed_tasks: record a failed ``index_document`` too

``ck_failed_tasks_task_name`` accepts a second task name. No row changes. The downgrade
keeps rows that hold the new name: it adds the old check as ``NOT VALID``, so it binds
new rows only.

Revision ID: a4f7e2c91b38
Revises: b61e0d7f4a25
Create Date: 2026-12-24 22:00:00.000000
"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a4f7e2c91b38"
down_revision: str | Sequence[str] | None = "b61e0d7f4a25"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Frozen literals: this revision must not change if the model changes.
_DROP = "ALTER TABLE public.failed_tasks DROP CONSTRAINT ck_failed_tasks_task_name"
_ADD = "ALTER TABLE public.failed_tasks ADD CONSTRAINT ck_failed_tasks_task_name CHECK "


def upgrade() -> None:
    op.execute(_DROP)
    op.execute(_ADD + "(task_name IN ('fetch_document', 'index_document'))")


def downgrade() -> None:
    op.execute(_DROP)
    op.execute(_ADD + "(task_name IN ('fetch_document')) NOT VALID")

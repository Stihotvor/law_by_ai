"""Re-run of a failed task: mark the registry row first, then queue the task once.

The row flips ``failed`` to ``requeued`` in one atomic UPDATE, so a double click queues
once. The registry state is append-only: a failed send does not flip the row back.
"""

from __future__ import annotations

import logging
from typing import Any, Protocol
from uuid import UUID

from core.failed_tasks import FailedTask
from core.security import require_admin_principal
from ui.components.auth import admin_only

_log = logging.getLogger(__name__)


class _Store(Protocol):
    def mark_requeued(self, failed_task_id: UUID) -> FailedTask | None: ...


class RequeueSendError(Exception):
    """The row is marked ``requeued`` but the queue did not take the task."""


@admin_only
def rerun(store: _Store, send: Any, task_id: UUID) -> bool:
    """Requeue one failed task. Return False when the row is not in state ``failed``.

    Raises ``PermissionError`` for a non-admin before any store or queue call, and
    ``RequeueSendError`` when the send fails after the row was marked.
    """
    require_admin_principal()
    row = store.mark_requeued(task_id)
    if row is None:
        return False
    try:
        send(
            row.task_name,
            kwargs={"source": row.args["source"], "external_id": row.args["external_id"]},
            headers={"tenant_id": row.tenant_id},
        )
    except Exception as exc:
        _log.error("failed task requeue send failed: %s", type(exc).__name__)
        raise RequeueSendError from None
    return True

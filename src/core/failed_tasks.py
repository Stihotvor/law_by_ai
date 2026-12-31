"""Failed-task registry: the record, the error and the input rules.

The tenant never travels as an argument. The adapter reads it from the tenant
context. The ``validate_*`` functions check the rules that do not need a
database; the adapter calls them before it writes. No I/O. The rules match the
CHECK constraints of the ``failed_tasks`` migration.
"""

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

# Input rules. The store checks them before it writes, so a bad value gives
# ValueError and not a database error. The migration repeats the same rules as
# CHECK constraints for writers that skip the store. Change both together.
# The recorded tasks with their arguments in positional order. The names must match
# ck_failed_tasks_task_name; the arguments are the allowlist (no CHECK).
TASK_ARGS: Mapping[str, tuple[str, ...]] = {
    "fetch_document": ("source", "external_id"),
    "index_document": ("document_id",),
    "fetch_web_page": ("url",),
}
TASK_NAMES: frozenset[str] = frozenset(TASK_ARGS)  # ck_failed_tasks_task_name
REASON_RETRIES_EXHAUSTED = "retries_exhausted"  # ck_failed_tasks_reason_code
REASON_PERMANENT = "permanent"  # ck_failed_tasks_reason_code
REASON_CODES: frozenset[str] = frozenset({REASON_RETRIES_EXHAUSTED, REASON_PERMANENT})
STATE_FAILED = "failed"  # ck_failed_tasks_state
STATE_REQUEUED = "requeued"  # ck_failed_tasks_state
ARG_KEYS: frozenset[str] = frozenset(k for keys in TASK_ARGS.values() for k in keys)
MAX_ARGS_BYTES: int = 4096  # ck_failed_tasks_args_size: octet_length(args::text)
MAX_TASK_ID_LENGTH: int = 64  # failed_tasks.task_id varchar(64)
ERROR_CLASS_PATTERN = re.compile(r"[A-Za-z_][A-Za-z0-9_.]{0,127}")  # ck_failed_tasks_error_class
MIN_LIST_LIMIT: int = 1
MAX_LIST_LIMIT: int = 100


@dataclass(frozen=True)
class FailedTask:
    """A failed task as stored for one tenant. Holds no traceback."""

    id: UUID
    task_id: str
    task_name: str
    tenant_id: str
    args: dict[str, str]
    error_class: str
    reason_code: str
    state: str
    created_at: datetime
    retried_at: datetime | None


class FailedTaskStoreError(Exception):
    """A store failure. Holds the operation and the SQLSTATE only, no data."""

    def __init__(self, operation: str, sqlstate: str | None = None) -> None:
        super().__init__(f"failed task store failed: operation={operation} sqlstate={sqlstate}")
        self.operation = operation
        self.sqlstate = sqlstate


def args_size(args: Mapping[str, object]) -> int:
    """Return the byte size of *args* as PostgreSQL prints it (``jsonb::text``)."""
    text = json.dumps(dict(args), ensure_ascii=False, separators=(", ", ": "))
    return len(text.encode("utf-8"))


def validate_args(args: Mapping[str, object]) -> None:
    """Raise ``ValueError`` for a key outside the allowlist, a non-string value or a big blob."""
    for key, value in args.items():
        if key not in ARG_KEYS:
            raise ValueError("args holds a key outside the allowlist")
        if not isinstance(value, str):
            raise ValueError("args values must be strings")
    if args_size(args) > MAX_ARGS_BYTES:
        raise ValueError(f"args are larger than {MAX_ARGS_BYTES} bytes")


def validate_record(
    task_id: str,
    task_name: str,
    args: Mapping[str, object],
    error_class: str,
    reason_code: str,
) -> None:
    """Raise ``ValueError`` unless every field of a new record passes its rule."""
    if not task_id.strip() or len(task_id) > MAX_TASK_ID_LENGTH:
        raise ValueError(f"task_id must be 1 to {MAX_TASK_ID_LENGTH} characters")
    if task_name not in TASK_NAMES:
        raise ValueError("task_name is not allowed")
    if reason_code not in REASON_CODES:
        raise ValueError("reason_code is not allowed")
    if ERROR_CLASS_PATTERN.fullmatch(error_class) is None:
        raise ValueError("error_class is not a class name")
    validate_args(args)


def validate_list_limit(limit: int) -> None:
    """Raise ``ValueError`` unless ``limit`` is 1 to 100."""
    if not MIN_LIST_LIMIT <= limit <= MAX_LIST_LIMIT:
        raise ValueError(f"limit must be between {MIN_LIST_LIMIT} and {MAX_LIST_LIMIT}")

"""Celery ``task_failure`` handler: record a failed fetch or index task for its tenant.

The signal fires only when retries are over (a retry raises ``Retry``, which is not
a failure). The tenant comes from the task request header and is validated first.
The row holds the allowlisted arguments (``core.failed_tasks.TASK_ARGS``), the error
class name and a reason code, never the exception message or a traceback.

The handler never raises: a store or database error is logged with its class
name only and swallowed.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Mapping, Sequence
from typing import Any

from celery.signals import task_failure

from agents.fetch.errors import FetchTransportError, RedirectNotAllowedError
from core.failed_tasks import (
    ERROR_CLASS_PATTERN,
    REASON_PERMANENT,
    REASON_RETRIES_EXHAUSTED,
    TASK_ARGS,
)
from core.security import tenant_context
from core.security.tenant import validate_tenant_id
from tasks import fetch
from tasks.celery_app import request_tenant
from tasks.index import RETRIED_ERRORS

_log = logging.getLogger(__name__)

MAX_ERROR_CLASS_LENGTH = 128  # ck_failed_tasks_error_class: 1 + {0,127} characters
FALLBACK_ERROR_CLASS = "Exception"
_BAD_CHARS = re.compile(r"[^A-Za-z0-9_.]")


def error_class_of(exception: BaseException) -> str:
    """Return the class name of *exception* as ``module.Qualname``; never its message."""
    cls = type(exception)
    name = (
        cls.__qualname__ if cls.__module__ == "builtins" else f"{cls.__module__}.{cls.__qualname__}"
    )
    name = _BAD_CHARS.sub("_", name)[:MAX_ERROR_CLASS_LENGTH]
    return name if ERROR_CLASS_PATTERN.fullmatch(name) else FALLBACK_ERROR_CLASS


def reason_code_of(exception: BaseException) -> str:
    """Return ``retries_exhausted`` for an error that was retried, else ``permanent``."""
    retried = isinstance(exception, (FetchTransportError, *RETRIED_ERRORS)) and not isinstance(
        exception, RedirectNotAllowedError
    )
    return REASON_RETRIES_EXHAUSTED if retried else REASON_PERMANENT


def _allowlisted_args(
    names: Sequence[str], args: Sequence[object] | None, kwargs: Mapping[str, object] | None
) -> dict[str, str] | None:
    """Return the arguments in *names* when all of them are strings, else ``None``."""
    merged: dict[str, object] = dict(zip(names, args or (), strict=False))
    merged.update({k: v for k, v in (kwargs or {}).items() if k in names})
    result: dict[str, str] = {}
    for key in names:
        value = merged.get(key)
        if not isinstance(value, str):
            return None
        result[key] = value
    return result


def _record(
    task_id: str, task_name: str, args: dict[str, str], exception: BaseException, tenant: str
) -> None:
    """Write one row inside the tenant context; log a store error by class name only."""
    try:
        with tenant_context(tenant):
            fetch._make_store().failed_task_store().record(
                task_id, task_name, args, error_class_of(exception), reason_code_of(exception)
            )
    except Exception as exc:
        _log.error("failed task record failed: %s", type(exc).__name__)


@task_failure.connect
def handle_task_failure(
    sender: Any = None,
    task_id: str | None = None,
    exception: BaseException | None = None,
    args: Sequence[object] | None = None,
    kwargs: Mapping[str, object] | None = None,
    **_: object,
) -> None:
    """Record a failed task of ``TASK_ARGS`` for its tenant; skip any other task."""
    try:
        name = str(getattr(sender, "name", None))
        if name not in TASK_ARGS or exception is None or not task_id:
            return
        try:
            tenant = validate_tenant_id(request_tenant(sender.request))
        except ValueError:
            _log.warning("failed task not recorded: tenant header missing or invalid")
            return
        allowed = _allowlisted_args(TASK_ARGS[name], args, kwargs)
        if allowed is None:
            _log.warning("failed task not recorded: arguments are not strings")
            return
        _record(task_id, name, allowed, exception, tenant)
    except Exception as exc:
        _log.error("failed task handler failed: %s", type(exc).__name__)

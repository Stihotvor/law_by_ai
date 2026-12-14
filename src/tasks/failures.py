"""Celery ``task_failure`` handler: record a failed ``fetch_document`` for its tenant.

The signal fires only when retries are over (a retry raises ``Retry``, which is not
a failure). The tenant comes from the task request header and is validated first.
The row holds the allowlisted arguments (``source``, ``external_id``), the error
class name and a reason code, never the exception message or a traceback.

The handler never raises: a store or database error is logged with its class
name only and swallowed.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Mapping, Sequence
from typing import Any

from celery.signals import task_failure, worker_process_shutdown
from sqlalchemy import Engine, create_engine

from agents.fetch.errors import FetchTransportError, RedirectNotAllowedError
from config.settings import get_settings
from core.failed_tasks import ERROR_CLASS_PATTERN
from core.security import tenant_context
from core.security.tenant import validate_tenant_id
from plugins.relational_db.failed_tasks import PostgresFailedTaskStore
from tasks.celery_app import FETCH_DOCUMENT

_log = logging.getLogger(__name__)

MAX_ERROR_CLASS_LENGTH = 128  # ck_failed_tasks_error_class: 1 + {0,127} characters
FALLBACK_ERROR_CLASS = "Exception"
REASON_RETRIES_EXHAUSTED = "retries_exhausted"  # ck_failed_tasks_reason_code
REASON_PERMANENT = "permanent"  # ck_failed_tasks_reason_code
_POSITIONAL = ("source", "external_id")  # fetch_document positional parameters, in order
_BAD_CHARS = re.compile(r"[^A-Za-z0-9_.]")

_engine: Engine | None = None
_store: PostgresFailedTaskStore | None = None


def _make_store() -> PostgresFailedTaskStore:
    """Return this worker process's registry store, built on first call."""
    # One engine per worker process, sized by the worker pool settings.
    # Call only inside a handler: never at import time or in the parent process.
    global _engine, _store
    if _store is None:
        settings = get_settings()
        pool = settings.worker_pool_config()
        engine = create_engine(
            settings.postgres_url,
            future=True,
            pool_size=pool.size,
            max_overflow=pool.max_overflow,
            pool_pre_ping=True,
        )
        _engine, _store = engine, PostgresFailedTaskStore(engine)
    return _store


@worker_process_shutdown.connect
def _close_store(**_: object) -> None:
    """Dispose this worker process's engine at child exit; build nothing if there is none."""
    global _engine, _store
    engine, _engine, _store = _engine, None, None
    if engine is None:
        return
    try:
        engine.dispose()
    except Exception as exc:
        _log.warning("failed task engine close failed: %s", type(exc).__name__)


def error_class_of(exception: BaseException) -> str:
    """Return the class name of *exception* as ``module.Qualname``; never its message."""
    cls = type(exception)
    name = (
        cls.__qualname__ if cls.__module__ == "builtins" else f"{cls.__module__}.{cls.__qualname__}"
    )
    name = _BAD_CHARS.sub("_", name)[:MAX_ERROR_CLASS_LENGTH]
    return name if ERROR_CLASS_PATTERN.fullmatch(name) else FALLBACK_ERROR_CLASS


def reason_code_of(exception: BaseException) -> str:
    """Return ``retries_exhausted`` for a transport error that was retried, else ``permanent``."""
    retried = isinstance(exception, FetchTransportError) and not isinstance(
        exception, RedirectNotAllowedError
    )
    return REASON_RETRIES_EXHAUSTED if retried else REASON_PERMANENT


def _tenant_of(request: Any) -> object:
    """Return the raw tenant value from the request, else from its headers."""
    value = request.get("tenant_id")
    if value is None:
        headers = getattr(request, "headers", None)
        if isinstance(headers, Mapping):
            value = headers.get("tenant_id")
    return value


def _allowlisted_args(
    args: Sequence[object] | None, kwargs: Mapping[str, object] | None
) -> dict[str, str] | None:
    """Return ``{source, external_id}`` when both are strings, else ``None``."""
    merged: dict[str, object] = dict(zip(_POSITIONAL, args or (), strict=False))
    merged.update({k: v for k, v in (kwargs or {}).items() if k in _POSITIONAL})
    result: dict[str, str] = {}
    for key in _POSITIONAL:
        value = merged.get(key)
        if not isinstance(value, str):
            return None
        result[key] = value
    return result


def _record(task_id: str, args: dict[str, str], exception: BaseException, tenant: str) -> None:
    """Write one row inside the tenant context; log a store error by class name only."""
    try:
        with tenant_context(tenant):
            _make_store().record(
                task_id, FETCH_DOCUMENT, args, error_class_of(exception), reason_code_of(exception)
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
    """Record a failed ``fetch_document`` for its tenant; skip any other task."""
    try:
        if getattr(sender, "name", None) != FETCH_DOCUMENT or exception is None or not task_id:
            return
        try:
            tenant = validate_tenant_id(_tenant_of(sender.request))
        except ValueError:
            _log.warning("failed task not recorded: tenant header missing or invalid")
            return
        allowed = _allowlisted_args(args, kwargs)
        if allowed is None:
            _log.warning("failed task not recorded: arguments are not strings")
            return
        _record(task_id, allowed, exception, tenant)
    except Exception as exc:
        _log.error("failed task handler failed: %s", type(exc).__name__)

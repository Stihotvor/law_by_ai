"""Connects the worker to the telemetry: one span per task run, and the health gauges.

The parent process of the worker exports the health, because it always runs and there is
one of it. The children run the tasks, so each child exports its own spans.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import httpx
from celery.signals import (
    task_postrun,
    task_prerun,
    worker_process_init,
    worker_process_shutdown,
    worker_ready,
    worker_shutdown,
)
from opentelemetry.trace import Span

from config.settings import get_settings
from core.health import PROBE_TIMEOUT_S, health
from core.observability.telemetry import (
    configure_telemetry,
    record_error,
    set_attributes,
    shutdown_telemetry,
    start_health_metrics,
    start_span,
)
from core.security.tenant import validate_tenant_id
from tasks.celery_app import request_tenant

_spans: dict[str, Span] = {}


def _answers(url: str) -> bool:
    try:
        response = httpx.get(url, timeout=PROBE_TIMEOUT_S, trust_env=False)
    except httpx.HTTPError:
        return False
    return response.is_success


def service_health() -> dict[str, bool]:
    """Return the state of each long-running service, by its Compose name."""
    settings = get_settings()
    state = {name: value == "up" for name, value in health().items() if name != "status"}
    scheme = "https" if settings.minio_secure else "http"
    state["s3"] = _answers(f"{scheme}://{settings.minio_endpoint}/healthz")
    if settings.app_health_url:
        state["app"] = _answers(settings.app_health_url)
    state["celery-worker"] = True  # this process answers
    return state


def _tenant(task: Any) -> str | None:
    try:
        return validate_tenant_id(request_tenant(task.request))
    except ValueError:
        return None


@worker_ready.connect
def _start_health(**_: object) -> None:
    start_health_metrics(service_health)


@worker_process_init.connect
def _start_traces(**_: object) -> None:
    configure_telemetry()


@worker_process_shutdown.connect
@worker_shutdown.connect
def _stop(**_: object) -> None:
    shutdown_telemetry()


@task_prerun.connect
def _start_span(task_id: str, task: Any, **_: object) -> None:
    _spans[task_id] = start_span("task.run", {"task.name": task.name, "tenant_id": _tenant(task)})


@task_postrun.connect
def _end_span(
    task_id: str, state: str | None = None, retval: object = None, **_: Mapping[str, object]
) -> None:
    current = _spans.pop(task_id, None)
    if current is None:
        return
    set_attributes(current, {"task.state": state})
    if state == "FAILURE":
        record_error(current, type(retval).__qualname__)
    current.end()

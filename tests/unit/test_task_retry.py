"""Retry options of the fetch task (failed-tasks T3)."""

from __future__ import annotations

from typing import Any

from agents.fetch.errors import FetchTransportError, RedirectNotAllowedError
from tasks.fetch import fetch_document


def test_retry_options_are_exact() -> None:
    task: Any = fetch_document
    assert task.autoretry_for == (FetchTransportError,)
    assert task.dont_autoretry_for == (RedirectNotAllowedError,)
    assert task.retry_backoff is True
    assert task.retry_backoff_max == 600
    assert task.retry_jitter is True
    assert task.max_retries == 3


def test_a_retry_keeps_the_tenant_header() -> None:
    """The retry message carries the custom headers, so the failure handler sees the tenant."""
    from celery.app.task import Context

    request = Context({"id": "task-1", "retries": 1, "headers": {"tenant_id": "t-1"}})
    task: Any = fetch_document
    signature = task.signature_from_request(
        request, ("sejm_eli", "DU/1"), None, countdown=1, retries=2
    )
    assert signature.options["headers"] == {"tenant_id": "t-1"}

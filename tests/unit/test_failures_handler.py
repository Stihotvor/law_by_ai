"""The task_failure handler: tenant check, allowlisted args, tenant reset, no message (T3)."""

from __future__ import annotations

import logging
from types import SimpleNamespace
from typing import Any

import pytest

from agents.document_indexer import DocumentChangedError
from agents.fetch.errors import FetchTransportError, RedirectNotAllowedError
from core.embeddings import EmbeddingError
from core.failed_tasks import ERROR_CLASS_PATTERN
from core.security import get_current_tenant
from storage.advisory_lock import AdvisoryLockTimeout
from storage.qdrant import VectorStoreError
from tasks import failures
from tasks.celery_app import FETCH_DOCUMENT, INDEX_DOCUMENT, PURGE_EXPIRED_FAILED_TASKS, app

SECRET = "secret-message-text"  # noqa: S105  (test text, not a password)


class Request:
    def __init__(self, tenant: object = None, headers: object = None) -> None:
        self._tenant = tenant
        self.headers = headers

    def get(self, key: str, default: object = None) -> object:
        return self._tenant if key == "tenant_id" and self._tenant is not None else default


class Sender:
    def __init__(self, name: str = FETCH_DOCUMENT, request: Request | None = None) -> None:
        self.name = name
        self.request = request or Request("t-1")


class Store:
    def __init__(self, error: Exception | None = None) -> None:
        self.calls: list[tuple[Any, ...]] = []
        self.tenants: list[str | None] = []
        self.error = error

    def record(self, *args: Any) -> bool:
        self.calls.append(args)
        self.tenants.append(get_current_tenant())
        if self.error:
            raise self.error
        return True


@pytest.fixture
def store(monkeypatch: pytest.MonkeyPatch) -> Store:
    fake = Store()
    holder = SimpleNamespace(failed_task_store=lambda: fake)
    monkeypatch.setattr(failures.fetch, "_make_store", lambda: holder)
    return fake


def _fire(
    sender: Sender,
    exc: BaseException | None = None,
    args: tuple[object, ...] = ("sejm", "DU/1"),
    kwargs: dict[str, object] | None = None,
) -> None:
    failures.handle_task_failure(
        sender=sender,
        task_id="tid-1",
        exception=exc or ValueError(SECRET),
        args=args,
        kwargs=kwargs,
    )


def test_records_transport_error_as_retries_exhausted(store: Store) -> None:
    _fire(Sender(), FetchTransportError(SECRET))
    task_id, name, args, error_class, reason = store.calls[0]
    assert (task_id, name, reason) == ("tid-1", FETCH_DOCUMENT, "retries_exhausted")
    assert args == {"source": "sejm", "external_id": "DU/1"}
    assert error_class == "agents.fetch.errors.FetchTransportError"
    assert store.tenants == ["t-1"]


def test_records_value_error_as_permanent_and_redirect_as_permanent(store: Store) -> None:
    _fire(Sender(), ValueError(SECRET))
    _fire(Sender(), RedirectNotAllowedError(SECRET))
    assert [c[4] for c in store.calls] == ["permanent", "permanent"]
    assert store.calls[0][3] == "ValueError"


def test_kwargs_are_used(store: Store) -> None:
    _fire(Sender(), args=(), kwargs={"source": "s", "external_id": "e", "tenant_id": "x"})
    assert store.calls[0][2] == {"source": "s", "external_id": "e"}


def test_tenant_falls_back_to_headers(store: Store) -> None:
    _fire(Sender(request=Request(None, {"tenant_id": "t-9"})))
    assert store.tenants == ["t-9"]


@pytest.mark.parametrize(
    "error",
    [
        VectorStoreError("upsert"),
        EmbeddingError("down", 503),
        DocumentChangedError("d"),
        AdvisoryLockTimeout(1, 5.0, None),
    ],
)
def test_failed_index_is_recorded_with_its_document(store: Store, error: Exception) -> None:
    _fire(Sender(name=INDEX_DOCUMENT), error, args=("doc-1",))
    _, name, args, _, reason = store.calls[0]
    assert (name, args, reason) == (INDEX_DOCUMENT, {"document_id": "doc-1"}, "retries_exhausted")


def test_other_task_is_skipped(store: Store, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING):
        _fire(Sender(name="purge_expired_answers"))
    assert store.calls == []
    assert caplog.text == ""


@pytest.mark.parametrize("tenant", [None, "", "a" * 65, 7, "bad tenant"])
def test_bad_tenant_writes_nothing_and_warns_once(
    store: Store, caplog: pytest.LogCaptureFixture, tenant: object
) -> None:
    with caplog.at_level(logging.WARNING, logger=failures.__name__):
        _fire(Sender(request=Request(tenant)))
    assert store.calls == []
    assert len(caplog.records) == 1
    assert "bad tenant" not in caplog.text
    assert "aaaa" not in caplog.text


@pytest.mark.parametrize("args", [(1, "x"), ("s",), (None, None)])
def test_non_string_args_are_skipped_with_one_warning(
    store: Store, caplog: pytest.LogCaptureFixture, args: tuple[object, ...]
) -> None:
    with caplog.at_level(logging.WARNING, logger=failures.__name__):
        _fire(Sender(), args=args)
    assert store.calls == []
    assert len(caplog.records) == 1


def test_store_error_is_swallowed_logged_without_message_and_tenant_reset(
    store: Store, caplog: pytest.LogCaptureFixture
) -> None:
    store.error = RuntimeError(SECRET)
    with caplog.at_level(logging.ERROR, logger=failures.__name__):
        _fire(Sender())
    assert get_current_tenant() is None
    assert "RuntimeError" in caplog.text
    assert SECRET not in caplog.text
    assert not caplog.records[0].exc_info
    store.error = None
    _fire(Sender(request=Request("t-2")))
    assert store.tenants == ["t-1", "t-2"]
    assert get_current_tenant() is None


def test_make_store_failure_is_swallowed(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def boom() -> Store:
        raise ValueError(SECRET)

    monkeypatch.setattr(failures.fetch, "_make_store", boom)
    with caplog.at_level(logging.ERROR, logger=failures.__name__):
        _fire(Sender())
    assert SECRET not in caplog.text
    assert get_current_tenant() is None


def test_error_class_never_holds_the_message() -> None:
    class Local(Exception):
        pass

    name = failures.error_class_of(Local(SECRET))
    assert SECRET not in name
    assert ERROR_CLASS_PATTERN.fullmatch(name)
    assert len(name) <= 128


def test_error_class_is_truncated() -> None:
    long_cls = type("A" * 300, (Exception,), {})
    name = failures.error_class_of(long_cls())
    assert ERROR_CLASS_PATTERN.fullmatch(name)


def test_beat_schedule_has_the_daily_entries_and_handler_module_is_included() -> None:
    tasks = {e["task"]: e["schedule"] for e in app.conf.beat_schedule.values()}
    assert set(tasks) == {
        "purge_expired_answers",
        "purge_expired_progress",
        PURGE_EXPIRED_FAILED_TASKS,
        "backfill_document_vectors",
        "sync_graph",
        "pack_document_versions",
        "update_law_versions",
        "fetch_act_titles",
    }
    assert (tasks[PURGE_EXPIRED_FAILED_TASKS].hour, tasks[PURGE_EXPIRED_FAILED_TASKS].minute) == (
        {3},
        {10},
    )
    assert "tasks.failures" in app.conf.include

"""``PostgresFailedTaskStore`` at unit level with a fake ``Session`` (no PostgreSQL)."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any, ClassVar
from uuid import uuid4

import pytest
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import OperationalError

from core.failed_tasks import FailedTaskStoreError
from core.security import PrincipalRequiredError, tenant_context
from plugins.relational_db import failed_tasks
from plugins.relational_db.failed_tasks import PostgresFailedTaskStore, requeue_statement

NOW = datetime(2026, 1, 2, tzinfo=UTC)
SECRET = "secret-external-id"  # noqa: S105
ARGS = {"source": "sejm", "external_id": SECRET}


def _row(**kw: Any) -> SimpleNamespace:
    base: dict[str, Any] = {
        "id": uuid4(),
        "task_id": "t1",
        "task_name": "fetch_document",
        "tenant_id": "ten",
        "args": ARGS,
        "error_class": "Boom",
        "reason_code": "permanent",
        "state": "failed",
        "created_at": NOW,
        "retried_at": None,
    }
    base.update(kw)
    return SimpleNamespace(**base)


class FakeResult:
    def __init__(self, value: Any = None, rows: list[Any] | None = None) -> None:
        self.value = value
        self.rows = rows or []

    def first(self) -> Any:
        return self.value

    def scalar_one_or_none(self) -> Any:
        return self.value

    def scalar_one(self) -> Any:
        return self.value

    def scalars(self) -> list[Any]:
        return self.rows


class FakeSession:
    instances: ClassVar[list[FakeSession]] = []
    script: ClassVar[dict[str, Any]] = {}

    def __init__(self, engine: Any, **kwargs: Any) -> None:
        self.executed: list[tuple[str, Any, Any]] = []
        self.committed = False
        FakeSession.instances.append(self)

    def __enter__(self) -> FakeSession:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def connection(self, **kwargs: Any) -> None:
        return None

    def commit(self) -> None:
        self.committed = True

    def execute(self, stmt: Any, params: Any = None) -> FakeResult:
        sql = str(stmt).lstrip().upper()
        kind = next(
            (
                w
                for w in ("SET LOCAL", "SELECT PUBLIC", "INSERT", "UPDATE", "SELECT")
                if sql.startswith(w)
            ),
            "OTHER",
        )
        self.executed.append((kind, stmt, params))
        out = FakeSession.script.get(kind, FakeResult())
        if isinstance(out, Exception):
            raise out
        return out  # type: ignore[no-any-return]


@pytest.fixture
def store(monkeypatch: pytest.MonkeyPatch) -> PostgresFailedTaskStore:
    FakeSession.instances = []
    FakeSession.script = {}
    monkeypatch.setattr(failed_tasks, "Session", FakeSession)
    monkeypatch.setattr(failed_tasks.event, "contains", lambda *a: True)
    return PostgresFailedTaskStore(object())  # type: ignore[arg-type]


def test_record_inserts_and_returns_true(store: PostgresFailedTaskStore) -> None:
    FakeSession.script["INSERT"] = FakeResult(value=(uuid4(),))
    with tenant_context("ten"):
        assert store.record("t1", "fetch_document", ARGS, "Boom", "permanent") is True
    session = FakeSession.instances[0]
    assert session.committed
    kinds = [k for k, _, _ in session.executed]
    assert kinds == ["SET LOCAL", "INSERT"]
    sql = str(session.executed[1][1].compile(dialect=postgresql.dialect()))
    assert "ON CONFLICT (task_id) DO NOTHING" in sql


def test_record_conflict_returns_false(store: PostgresFailedTaskStore) -> None:
    FakeSession.script["INSERT"] = FakeResult(value=None)
    with tenant_context("ten"):
        assert store.record("t1", "fetch_document", ARGS, "Boom", "permanent") is False


def test_record_without_tenant_raises_before_database(store: PostgresFailedTaskStore) -> None:
    with pytest.raises(PrincipalRequiredError):
        store.record("t1", "fetch_document", ARGS, "Boom", "permanent")
    assert FakeSession.instances == []


def test_record_validates_before_database(store: PostgresFailedTaskStore) -> None:
    with tenant_context("ten"), pytest.raises(ValueError, match="reason_code"):
        store.record("t1", "fetch_document", ARGS, "Boom", "nope")
    assert FakeSession.instances == []


def test_list_failed_validates_limit_and_needs_tenant(store: PostgresFailedTaskStore) -> None:
    with tenant_context("ten"):
        for bad in (0, 101):
            with pytest.raises(ValueError, match="limit"):
                store.list_failed(bad)
    with pytest.raises(PrincipalRequiredError):
        store.list_failed(10)
    assert FakeSession.instances == []


def test_list_failed_maps_rows(store: PostgresFailedTaskStore) -> None:
    FakeSession.script["SELECT"] = FakeResult(rows=[_row(), _row(task_id="t2")])
    with tenant_context("ten"):
        result = store.list_failed(2)
    assert [t.task_id for t in result] == ["t1", "t2"]
    assert result[0].args == ARGS


def test_mark_requeued_statement_filters_state_failed() -> None:
    sql = str(requeue_statement(uuid4(), "ten").compile(dialect=postgresql.dialect()))
    assert "failed_tasks.state =" in sql
    assert "retried_at=now()" in sql.replace(" ", "")
    assert "RETURNING" in sql
    compiled = requeue_statement(uuid4(), "ten").compile(dialect=postgresql.dialect())
    assert "failed" in compiled.params.values()


def test_mark_requeued_returns_row_then_none(store: PostgresFailedTaskStore) -> None:
    FakeSession.script["UPDATE"] = FakeResult(value=_row(state="requeued", retried_at=NOW))
    with tenant_context("ten"):
        first = store.mark_requeued(uuid4())
        FakeSession.script["UPDATE"] = FakeResult(value=None)
        second = store.mark_requeued(uuid4())
    assert first is not None
    assert first.state == "requeued"
    assert second is None


def test_mark_requeued_needs_tenant(store: PostgresFailedTaskStore) -> None:
    with pytest.raises(PrincipalRequiredError):
        store.mark_requeued(uuid4())


def test_purge_calls_function_and_commits(store: PostgresFailedTaskStore) -> None:
    FakeSession.script["SELECT PUBLIC"] = FakeResult(value=3)
    assert store.purge_expired(30, 100) == 3
    session = FakeSession.instances[0]
    assert session.committed
    assert session.executed[1][2] == {"days": 30, "batch": 100}


def test_database_error_is_safe(
    store: PostgresFailedTaskStore, caplog: pytest.LogCaptureFixture
) -> None:
    class Orig(Exception):
        sqlstate = "40001"

    FakeSession.script["INSERT"] = OperationalError(f"INSERT {SECRET}", {"a": SECRET}, Orig(SECRET))
    caplog.set_level(logging.DEBUG)
    with tenant_context("ten"), pytest.raises(FailedTaskStoreError) as info:
        store.record("t1", "fetch_document", ARGS, "Boom", "permanent")
    assert info.value.operation == "record"
    assert info.value.sqlstate == "40001"
    assert info.value.__cause__ is None
    assert SECRET not in str(info.value)
    assert SECRET not in caplog.text
    assert "sqlstate=40001" in caplog.text

"""``PostgresProgressStore`` at unit level with a fake ``Session`` (no PostgreSQL).

The integration twin ``tests/integration/test_progress_store.py`` runs on a live database.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import OperationalError

from core.progress import ProgressStoreError, StepTick
from core.security import PrincipalRequiredError, tenant_context
from plugins.relational_db import progress
from plugins.relational_db.postgres import PostgreSQLStore
from plugins.relational_db.progress import PostgresProgressStore

NOW = datetime(2026, 1, 2, tzinfo=UTC)
SECRET = "secret-user-id"  # noqa: S105


class FakeSession:
    """Records SQL with its parameters; ``rows`` answers each SELECT, ``error`` raises."""

    def __init__(self) -> None:
        self.executed: list[tuple[str, dict[str, Any]]] = []
        self.commits = 0
        self.options: Any = None
        self.scalar: Any = 7
        self.rows: list[Any] = []
        self.error: Exception | None = None

    def __enter__(self) -> FakeSession:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def connection(self, *, execution_options: Any) -> None:
        self.options = execution_options

    def commit(self) -> None:
        self.commits += 1

    def execute(self, stmt: Any, params: dict[str, Any] | None = None) -> Any:
        if self.error is not None:
            raise self.error
        compiled = stmt.compile(dialect=postgresql.dialect())
        self.executed.append((str(compiled), params or dict(compiled.params)))
        if self.rows:
            return self.rows
        return SimpleNamespace(
            scalar_one_or_none=lambda: self.scalar, scalar_one=lambda: self.scalar
        )

    def of(self, word: str) -> list[tuple[str, dict[str, Any]]]:
        return [e for e in self.executed if e[0].startswith(word)]


@pytest.fixture
def session(monkeypatch: pytest.MonkeyPatch) -> FakeSession:
    fake = FakeSession()
    monkeypatch.setattr(progress, "Session", lambda _engine: fake)
    return fake


@pytest.fixture
def store(session: FakeSession, monkeypatch: pytest.MonkeyPatch) -> PostgresProgressStore:
    monkeypatch.setattr(progress.event, "contains", lambda *_a: True)
    return PostgresProgressStore(object())  # type: ignore[arg-type]


def test_constructor_registers_the_rls_hook_when_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    applied: list[object] = []
    monkeypatch.setattr(progress.event, "contains", lambda *_a: False)
    monkeypatch.setattr(progress, "apply_tenant_rls", applied.append)
    engine = object()
    PostgresProgressStore(engine)  # type: ignore[arg-type]
    assert applied == [engine]


def test_confirm_replaces_an_older_tick_in_one_transaction(
    store: PostgresProgressStore, session: FakeSession
) -> None:
    with tenant_context("T"):
        assert store.confirm("u1", "pesel", "step-1", 4) is True
    assert session.options == {"isolation_level": "READ COMMITTED"}
    assert "lock_timeout = '5s'" in session.executed[0][0]
    ((deleted, _),) = session.of("DELETE")
    assert "revision <" in deleted
    ((inserted, params),) = session.of("INSERT")
    assert "ON CONFLICT DO NOTHING" in inserted
    assert params == {
        "tenant_id": "T",
        "user_id": "u1",
        "procedure_id": 7,
        "step_key": "step-1",
        "revision": 4,
    }
    assert session.commits == 1


def test_confirm_of_a_step_that_is_not_current_writes_nothing(
    store: PostgresProgressStore, session: FakeSession
) -> None:
    session.scalar = None
    with tenant_context("T"):
        assert store.confirm("u1", "pesel", "step-1", 4) is False
    assert session.of("DELETE") == []
    assert session.of("INSERT") == []


def test_withdraw_filters_by_tenant_user_and_step(
    store: PostgresProgressStore, session: FakeSession
) -> None:
    with tenant_context("T"):
        store.withdraw("u1", "pesel", "step-1")
    ((_, params),) = session.of("DELETE")
    assert sorted(params.values()) == ["T", "pesel", "step-1", "u1"]
    assert session.commits == 1


def test_list_groups_the_ticks_by_procedure(
    store: PostgresProgressStore, session: FakeSession
) -> None:
    session.rows = [
        SimpleNamespace(slug="b", step_key="k1", revision=1, confirmed_at=NOW),
        SimpleNamespace(slug="b", step_key="k2", revision=2, confirmed_at=NOW),
        SimpleNamespace(slug="a", step_key="k1", revision=3, confirmed_at=NOW),
    ]
    with tenant_context("T"):
        found = store.list_for_user("u1")
    assert list(found) == ["b", "a"]
    assert found["b"] == {"k1": StepTick(1, NOW), "k2": StepTick(2, NOW)}
    assert {"T", "u1"} <= set(session.executed[0][1].values())


def test_purge_calls_the_function_once(store: PostgresProgressStore, session: FakeSession) -> None:
    assert store.purge_expired(90, 10) == 7
    ((_, params),) = session.of("SELECT public.purge_expired_progress")
    assert params == {"days": 90, "batch": 10}
    assert session.commits == 1


def test_no_tenant_runs_no_sql(store: PostgresProgressStore, session: FakeSession) -> None:
    with tenant_context(None):
        assert store.list_for_user("u1") == {}
        with pytest.raises(PrincipalRequiredError):
            store.confirm("u1", "pesel", "step-1", 1)
        with pytest.raises(PrincipalRequiredError):
            store.withdraw("u1", "pesel", "step-1")
    assert session.executed == []


CALLS: dict[str, Callable[[PostgresProgressStore], object]] = {
    "confirm": lambda s: s.confirm(SECRET, "pesel", "step-1", 1),
    "withdraw": lambda s: s.withdraw(SECRET, "pesel", "step-1"),
    "list_for_user": lambda s: s.list_for_user(SECRET),
    "purge_expired": lambda s: s.purge_expired(90, 1),
}


@pytest.mark.parametrize("operation", CALLS)
def test_database_error_maps_without_data(
    store: PostgresProgressStore,
    session: FakeSession,
    caplog: pytest.LogCaptureFixture,
    operation: str,
) -> None:
    cause = Exception(SECRET)
    cause.sqlstate = "55P03"  # type: ignore[attr-defined]
    session.error = OperationalError(SECRET, {}, cause)
    with (
        caplog.at_level(logging.DEBUG),
        tenant_context("T"),
        pytest.raises(ProgressStoreError) as info,
    ):
        CALLS[operation](store)
    assert (info.value.operation, info.value.sqlstate) == (operation, "55P03")
    assert info.value.__cause__ is None
    assert SECRET not in caplog.text
    assert session.commits == 0


def test_accessor_builds_the_store_on_the_engine(monkeypatch: pytest.MonkeyPatch) -> None:
    owner = PostgreSQLStore()
    monkeypatch.setattr(owner, "initialize", lambda: None)
    with pytest.raises(RuntimeError, match="not initialized"):
        owner.progress_store()
    engine: Any = object()
    owner._engine = engine
    monkeypatch.setattr(progress.event, "contains", lambda *_a: True)
    assert owner.progress_store()._engine is engine


def test_clear_filters_by_tenant_user_and_procedure(
    store: PostgresProgressStore, session: FakeSession
) -> None:
    with tenant_context("T"):
        store.clear("u1", "pesel")
    ((_, params),) = session.of("DELETE")
    assert sorted(params.values()) == ["T", "pesel", "u1"]
    assert session.commits == 1


def test_clear_refuses_a_bad_slug_and_no_tenant(
    store: PostgresProgressStore, session: FakeSession
) -> None:
    with tenant_context("T"), pytest.raises(ValueError, match="slug"):
        store.clear("u1", "Not A Slug")
    with pytest.raises(PrincipalRequiredError):
        store.clear("u1", "pesel")
    assert session.executed == []

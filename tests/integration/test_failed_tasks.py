"""failed_tasks table, RLS, grants, purge function, migration and store (failed-tasks T2).

A scratch database at head holds the data tests: the owner ``lawbyai_owner`` sets
up rows, assertions run as ``lawbyai_app``. The migration round trip uses a second
scratch database. Skipped if PostgreSQL is unreachable.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from factories.scratch_db import ScratchDb, scratch_database, tenant_sql
from sqlalchemy import create_engine
from sqlalchemy.exc import DBAPIError

from agents.fetch.contracts import DocumentRef
from agents.fetch.errors import FetchTransportError
from core.failed_tasks import FailedTaskStoreError
from core.security import PrincipalRequiredError, get_current_tenant, tenant_context
from data.autogen import AUTOGEN_COMPARE_OPTS
from data.models import Base
from plugins.relational_db import tenant_models  # noqa: F401  (registers the tables on Base)
from plugins.relational_db.failed_tasks import PostgresFailedTaskStore
from tasks import failures, fetch  # noqa: F401  (failures registers the signal handler)
from tasks.celery_app import FETCH_DOCUMENT

pytestmark = pytest.mark.integration

REPO_ROOT = Path(__file__).resolve().parents[2]
PREVIOUS_REVISION = "845ec83746a4"
FAILED_TASKS_REVISION = "b7d2e4f9a613"
INSUFFICIENT_PRIVILEGE = "42501"
INVALID_PARAMETER = "22023"
CHECK_VIOLATION = "23514"

INSERT_TENANT = "INSERT INTO tenants (id, name) VALUES (:id, 'failed tasks test')"
INSERT_ROW = (
    "INSERT INTO failed_tasks (task_id, task_name, tenant_id, args, error_class, reason_code, "
    "created_at) VALUES (:task_id, 'fetch_document', :tid, CAST(:args AS jsonb), 'Boom', "
    "'permanent', now() - make_interval(days => :age))"
)
COUNT = "SELECT count(*) FROM failed_tasks"
POLICY = (
    "SELECT count(*), min(pg_get_expr(polqual, polrelid)), "
    "min(pg_get_expr(polwithcheck, polrelid)), min(polcmd::text) FROM pg_policy "
    "WHERE polrelid = 'public.failed_tasks'::regclass"
)
POLICY_EXPRESSION = (
    "((tenant_id)::text = NULLIF(current_setting('app.current_tenant'::text, true), ''::text))"
)


def _alembic_config() -> Config:
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(REPO_ROOT / "migrations"))
    return cfg


def _sqlstate(error: DBAPIError) -> str | None:
    orig = error.orig
    return getattr(orig, "sqlstate", None) or getattr(orig, "pgcode", None)


def _scalar(url: str, tenant: str, sql: str, **params: Any) -> Any:
    return tenant_sql(url, tenant, sql, **params)[0][0]


@pytest.fixture(scope="module")
def scratch() -> Iterator[ScratchDb]:
    """Throwaway database at head, migrated by the owner; the env URLs point at it."""
    with scratch_database("ftsch") as db, pytest.MonkeyPatch.context() as mp:
        mp.setenv("POSTGRES_URL", db.app_url)
        mp.setenv("POSTGRES_OWNER_URL", db.owner_url)
        command.upgrade(_alembic_config(), "head")
        yield db


class Tenant:
    """A tenant made by the owner."""

    def __init__(self, db: ScratchDb) -> None:
        self.db = db
        self.id = f"t-{uuid.uuid4().hex[:10]}"
        tenant_sql(db.owner_url, self.id, INSERT_TENANT, id=self.id)

    def row(self, *, age: int = 0, args: str = "{}") -> str:
        """Insert a failed row as the owner; *age* is in days. Return its task_id."""
        task_id = f"task-{uuid.uuid4().hex[:12]}"
        tenant_sql(
            self.db.owner_url, self.id, INSERT_ROW, task_id=task_id, tid=self.id, args=args, age=age
        )
        return task_id

    def count(self) -> int:
        """Rows this tenant sees, counted as the owner."""
        return int(_scalar(self.db.owner_url, self.id, COUNT))


@pytest.fixture
def pair(scratch: ScratchDb) -> tuple[Tenant, Tenant]:
    return Tenant(scratch), Tenant(scratch)


def _store(url: str) -> Iterator[PostgresFailedTaskStore]:
    engine = create_engine(url, future=True)
    try:
        yield PostgresFailedTaskStore(engine)
    finally:
        engine.dispose()


@pytest.fixture
def store(scratch: ScratchDb) -> Iterator[PostgresFailedTaskStore]:
    yield from _store(scratch.app_url)


# --- RLS and grants ---------------------------------------------------------------------


def test_empty_tenant_sees_nothing_and_cannot_insert(
    scratch: ScratchDb, pair: tuple[Tenant, Tenant]
) -> None:
    a, _ = pair
    a.row()
    assert _scalar(scratch.app_url, "", COUNT) == 0
    with pytest.raises(DBAPIError) as info:
        tenant_sql(scratch.app_url, "", INSERT_ROW, task_id="x1", tid=a.id, args="{}", age=0)
    assert _sqlstate(info.value) == INSUFFICIENT_PRIVILEGE


def test_tenant_cannot_read_or_update_another_tenants_rows(
    scratch: ScratchDb, pair: tuple[Tenant, Tenant]
) -> None:
    a, b = pair
    a.row()
    assert _scalar(scratch.app_url, b.id, COUNT) == 0
    update = "UPDATE failed_tasks SET state = 'requeued', retried_at = now() RETURNING id"
    assert tenant_sql(scratch.app_url, b.id, update) == []
    assert _scalar(scratch.app_url, a.id, COUNT) == 1


def test_tenant_cannot_insert_a_row_for_another_tenant(
    scratch: ScratchDb, pair: tuple[Tenant, Tenant]
) -> None:
    a, b = pair
    with pytest.raises(DBAPIError) as info:
        tenant_sql(scratch.app_url, a.id, INSERT_ROW, task_id="x2", tid=b.id, args="{}", age=0)
    assert _sqlstate(info.value) == INSUFFICIENT_PRIVILEGE
    assert b.count() == 0


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM failed_tasks",
        "UPDATE failed_tasks SET error_class = 'X'",
        "UPDATE failed_tasks SET args = '{}'::jsonb",
        "TRUNCATE failed_tasks",
    ],
    ids=["delete", "update_error_class", "update_args", "truncate"],
)
def test_app_role_cannot_delete_truncate_or_update_other_columns(
    scratch: ScratchDb, pair: tuple[Tenant, Tenant], sql: str
) -> None:
    a, _ = pair
    a.row()
    with pytest.raises(DBAPIError) as info:
        tenant_sql(scratch.app_url, a.id, sql)
    assert _sqlstate(info.value) == INSUFFICIENT_PRIVILEGE
    assert a.count() == 1


def test_catalog_has_one_forced_tenant_only_policy(scratch: ScratchDb) -> None:
    flags = (
        "SELECT relrowsecurity, relforcerowsecurity FROM pg_class WHERE relname = 'failed_tasks'"
    )
    assert tuple(tenant_sql(scratch.app_url, "", flags)[0]) == (True, True)
    count, using, check, cmd = tuple(tenant_sql(scratch.app_url, "", POLICY)[0])
    assert count == 1
    assert using == POLICY_EXPRESSION
    assert check == POLICY_EXPRESSION
    assert cmd == "*"


# --- CHECK constraints ------------------------------------------------------------------


def test_args_of_4097_bytes_are_rejected_and_4096_pass(
    scratch: ScratchDb, pair: tuple[Tenant, Tenant]
) -> None:
    a, _ = pair
    overhead = len('{"source": ""}')
    ok = '{"source": "' + "a" * (4096 - overhead) + '"}'
    bad = '{"source": "' + "a" * (4097 - overhead) + '"}'
    a.row(args=ok)
    with pytest.raises(DBAPIError) as info:
        a.row(args=bad)
    assert _sqlstate(info.value) == CHECK_VIOLATION


@pytest.mark.parametrize("args", ["[]", '"x"', "1"])
def test_args_must_be_an_object(scratch: ScratchDb, pair: tuple[Tenant, Tenant], args: str) -> None:
    a, _ = pair
    with pytest.raises(DBAPIError) as info:
        a.row(args=args)
    assert _sqlstate(info.value) == CHECK_VIOLATION


def test_state_and_retried_at_must_agree(scratch: ScratchDb, pair: tuple[Tenant, Tenant]) -> None:
    a, _ = pair
    a.row()
    with pytest.raises(DBAPIError) as info:
        tenant_sql(scratch.app_url, a.id, "UPDATE failed_tasks SET state = 'requeued'")
    assert _sqlstate(info.value) == CHECK_VIOLATION


# --- purge function ---------------------------------------------------------------------


def _purge(url: str, *args: int) -> int:
    marks = ", ".join(f":p{i}" for i in range(len(args)))
    params = {f"p{i}": value for i, value in enumerate(args)}
    return int(_scalar(url, "", f"SELECT public.purge_failed_tasks({marks})", **params))


def test_purge_removes_only_rows_older_than_retention(
    scratch: ScratchDb, pair: tuple[Tenant, Tenant]
) -> None:
    a, b = pair
    for tenant in (a, b):
        tenant.row(age=31)
        tenant.row(age=1)
    assert _purge(scratch.app_url, 30) >= 2
    assert (a.count(), b.count()) == (1, 1)


@pytest.mark.parametrize("args", [(29,), (30, 0), (30, 10001)])
def test_purge_refuses_bad_arguments(
    scratch: ScratchDb, pair: tuple[Tenant, Tenant], args: tuple[int, ...]
) -> None:
    a, _ = pair
    a.row(age=400)
    with pytest.raises(DBAPIError) as info:
        _purge(scratch.app_url, *args)
    assert _sqlstate(info.value) == INVALID_PARAMETER
    assert a.count() == 1


# --- store ------------------------------------------------------------------------------

ARGS = {"source": "sejm", "external_id": "DU/2020/1"}


def test_store_record_is_idempotent_on_task_id(
    store: PostgresFailedTaskStore, pair: tuple[Tenant, Tenant]
) -> None:
    a, _ = pair
    with tenant_context(a.id):
        assert store.record("same-id", "fetch_document", ARGS, "Boom", "permanent") is True
        assert store.record("same-id", "fetch_document", ARGS, "Boom", "permanent") is False
        assert len(store.list_failed(10)) == 1


def test_store_lists_only_own_rows_newest_first(
    store: PostgresFailedTaskStore, pair: tuple[Tenant, Tenant]
) -> None:
    a, b = pair
    with tenant_context(a.id):
        store.record("a-1", "fetch_document", ARGS, "Boom", "permanent")
        store.record("a-2", "fetch_document", ARGS, "Boom", "retries_exhausted")
    with tenant_context(b.id):
        store.record("b-1", "fetch_document", ARGS, "Boom", "permanent")
        assert [t.task_id for t in store.list_failed(10)] == ["b-1"]
    with tenant_context(a.id):
        assert [t.task_id for t in store.list_failed(10)] == ["a-2", "a-1"]


def test_store_requeue_twice_returns_none_the_second_time(
    store: PostgresFailedTaskStore, pair: tuple[Tenant, Tenant]
) -> None:
    a, b = pair
    with tenant_context(a.id):
        store.record("rq-1", "fetch_document", ARGS, "Boom", "permanent")
        failed = store.list_failed(1)[0]
        with tenant_context(b.id):
            assert store.mark_requeued(failed.id) is None
        first = store.mark_requeued(failed.id)
        assert first is not None
        assert (first.state, first.retried_at is not None) == ("requeued", True)
        assert store.mark_requeued(failed.id) is None


def test_store_needs_a_tenant(store: PostgresFailedTaskStore) -> None:
    with pytest.raises(PrincipalRequiredError):
        store.list_failed(1)


def test_store_error_carries_sqlstate_only(
    store: PostgresFailedTaskStore, scratch: ScratchDb
) -> None:
    with tenant_context("no-such-tenant"), pytest.raises(FailedTaskStoreError) as info:
        store.record("fk-1", "fetch_document", ARGS, "Boom", "permanent")
    assert info.value.operation == "record"
    assert info.value.sqlstate in {INSUFFICIENT_PRIVILEGE, "23503"}
    assert "fk-1" not in str(info.value)


def test_store_purge_expired(store: PostgresFailedTaskStore, pair: tuple[Tenant, Tenant]) -> None:
    a, _ = pair
    a.row(age=40)
    assert store.purge_expired(30, 10000) >= 1
    assert a.count() == 0


# --- migration --------------------------------------------------------------------------


def _tables(url: str) -> int:
    sql = "SELECT count(*) FROM pg_class WHERE relkind = 'r' AND relname = 'failed_tasks'"
    return int(_scalar(url, "", sql))


@pytest.fixture
def migrating(monkeypatch: pytest.MonkeyPatch) -> Iterator[ScratchDb]:
    """Scratch database at the previous revision; the env URLs point at it."""
    with scratch_database("ftmig") as db:
        monkeypatch.setenv("POSTGRES_URL", db.app_url)
        monkeypatch.setenv("POSTGRES_OWNER_URL", db.owner_url)
        command.upgrade(_alembic_config(), PREVIOUS_REVISION)
        yield db


def test_round_trip_and_no_metadata_difference(migrating: ScratchDb) -> None:
    cfg = _alembic_config()
    command.upgrade(cfg, "head")
    assert _tables(migrating.app_url) == 1
    engine = create_engine(migrating.app_url, future=True)
    try:
        with engine.connect() as conn:
            context = MigrationContext.configure(conn, opts=dict(AUTOGEN_COMPARE_OPTS))
            assert compare_metadata(context, Base.metadata) == []
    finally:
        engine.dispose()
    command.downgrade(cfg, f"{FAILED_TASKS_REVISION}-1")
    assert _tables(migrating.app_url) == 0
    command.upgrade(cfg, "head")
    assert _tables(migrating.app_url) == 1


# --- fetch task failure path (T3) ---------------------------------------------------------

SECRET_MESSAGE = "secret-network-message"  # noqa: S105  (test text, not a password)
ROWS = "SELECT task_id, args::text, error_class, reason_code FROM failed_tasks"


class _BrokenAgent:
    """The network edge: building a ref works, the fetch raises a message we must not store."""

    def make_ref(self, source: str, external_id: str) -> DocumentRef:
        return DocumentRef(source=source, external_id=external_id, url="https://example.gov.pl/x")

    def fetch_document(self, *_: Any, **__: Any) -> None:
        raise ValueError(SECRET_MESSAGE)

    def close(self) -> None:
        return None


@pytest.fixture
def worker_path(scratch: ScratchDb, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Eager Celery app on the real stores; only the fetch agent is replaced."""
    from tasks.celery_app import app

    old = (app.conf.task_always_eager, app.conf.task_eager_propagates)
    app.conf.task_always_eager = True
    app.conf.task_eager_propagates = True
    monkeypatch.setattr(fetch, "_store", None)
    monkeypatch.setattr(fetch, "_make_agent", lambda _rejection: _BrokenAgent())
    try:
        yield
    finally:
        app.conf.task_always_eager, app.conf.task_eager_propagates = old
        fetch._close_store()


def _run_fetch(headers: dict[str, str] | None) -> None:
    task: Any = fetch.fetch_document
    with pytest.raises(ValueError, match=SECRET_MESSAGE):
        task.apply(args=("sejm_eli", "DU/2020/1"), headers=headers).get()


@pytest.mark.usefixtures("worker_path")
def test_failing_fetch_writes_one_row_for_its_tenant_only(
    scratch: ScratchDb, pair: tuple[Tenant, Tenant]
) -> None:
    a, b = pair
    _run_fetch({"tenant_id": a.id})
    rows = tenant_sql(scratch.owner_url, a.id, ROWS)
    assert len(rows) == 1
    _, args, error_class, reason = tuple(rows[0])
    assert (error_class, reason) == ("ValueError", "permanent")
    assert "DU/2020/1" in args
    assert SECRET_MESSAGE not in " ".join(str(v) for v in rows[0])
    assert b.count() == 0
    assert get_current_tenant() is None


@pytest.mark.usefixtures("worker_path")
def test_no_tenant_fetch_after_a_failure_saves_nothing_for_the_first_tenant(
    scratch: ScratchDb, pair: tuple[Tenant, Tenant]
) -> None:
    a, b = pair
    _run_fetch({"tenant_id": a.id})
    assert a.count() == 1
    _run_fetch(None)
    _run_fetch({"tenant_id": "x" * 65})
    assert a.count() == 1
    assert b.count() == 0
    task: Any = fetch.fetch_document
    assert task.name == FETCH_DOCUMENT


class _TransportFailingAgent(_BrokenAgent):
    """The network edge: every fetch fails with a retryable transport error."""

    calls = 0

    def fetch_document(self, *_: Any, **__: Any) -> None:
        type(self).calls += 1
        raise FetchTransportError(SECRET_MESSAGE)


@pytest.mark.usefixtures("worker_path")
def test_transport_error_writes_one_row_after_the_last_retry(
    scratch: ScratchDb, pair: tuple[Tenant, Tenant], monkeypatch: pytest.MonkeyPatch
) -> None:
    a, b = pair
    _TransportFailingAgent.calls = 0
    monkeypatch.setattr(fetch, "_make_agent", lambda _rejection: _TransportFailingAgent())
    task: Any = fetch.fetch_document
    # Eager mode runs each retry inline and skips the countdown, so this stays fast.
    monkeypatch.setattr(task, "retry_backoff", False)
    monkeypatch.setattr(task, "retry_jitter", False)
    with pytest.raises(FetchTransportError):
        task.apply(args=("sejm_eli", "DU/2020/1"), headers={"tenant_id": a.id}).get()
    assert _TransportFailingAgent.calls == fetch.MAX_RETRIES + 1
    rows = tenant_sql(scratch.owner_url, a.id, ROWS)
    assert len(rows) == 1
    _, _, error_class, reason = tuple(rows[0])
    assert (error_class, reason) == (
        "agents.fetch.errors.FetchTransportError",
        "retries_exhausted",
    )
    assert SECRET_MESSAGE not in " ".join(str(v) for v in rows[0])
    assert b.count() == 0

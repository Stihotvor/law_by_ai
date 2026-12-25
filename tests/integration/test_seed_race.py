"""The seed yields to a concurrent admin upload (atomic seed ownership guard).

Marked ``integration``: the repository and the seed run as ``lawbyai_app`` on a real
PostgreSQL. An admin session holds the row lock with an uncommitted write; a monitor
polls ``pg_stat_activity`` until the seed waits on a lock, so no test depends on
timing. Rows are removed as the owner role (the app role has no DELETE). Skipped if
PostgreSQL is unreachable.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date
from functools import partial
from pathlib import Path
from threading import Thread
from typing import Any

import pytest
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session
from users_helpers import OwnerSql

from core.procedures import (
    Procedure,
    ProcedureService,
    ProcedureStoreError,
    SeedError,
    SeedReport,
    parse_procedure_yaml,
    seed,
)
from core.procedures.seed import SEED_PRINCIPAL
from plugins.relational_db import procedures
from plugins.relational_db.procedures import ISOLATION, PostgresProcedureRepository

pytestmark = pytest.mark.integration

TENANT = "seed-race"
ADMIN = "admin@example.test"
SEED_ACTOR = SEED_PRINCIPAL.email
TODAY = date(2026, 6, 1)
_BLOCK_TIMEOUT_S = 10.0
_BLOCK_POLL_S = 0.05
_JOIN_TIMEOUT_S = 30
_SEED_APP = f"seed-race-{uuid.uuid4().hex[:8]}"
_BLOCKED_SQL = (
    "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() "
    "AND pid <> pg_backend_pid() AND pid <> :holder AND wait_event_type = 'Lock' "
    "AND application_name = :app"
)
_COUNT_SQL = (
    "SELECT count(*) FROM procedure_revision r JOIN procedure p ON p.id = r.procedure_id "
    "WHERE p.slug = :s"
)
_NEWEST_ACTOR_SQL = (
    "SELECT r.actor FROM procedure_revision r JOIN procedure p ON p.id = r.procedure_id "
    "WHERE p.slug = :s ORDER BY r.revision DESC LIMIT 1"
)
_CLEANUP_SQL = (
    "DELETE FROM procedure_revision WHERE procedure_id IN "
    "(SELECT id FROM procedure WHERE slug = :s)",
    "DELETE FROM procedure_step WHERE procedure_id IN (SELECT id FROM procedure WHERE slug = :s)",
    "DELETE FROM procedure WHERE slug = :s",
)


def _yaml(slug: str, title: str) -> str:
    return (
        f"schema_version: 1\nslug: {slug}\ntitle: {title}\nsteps:\n"
        "  - key: first-step\n    text: Do the thing\n"
        "    source_url: https://example.test/a\n    last_checked: 2026-05-01\n"
        "    verify_with_office: City office\n"
    )


def _procedure(slug: str, title: str) -> Procedure:
    return parse_procedure_yaml(_yaml(slug, title), TODAY)


@pytest.fixture
def slug(owner_sql: OwnerSql) -> Iterator[str]:
    name = f"seed-race-{uuid.uuid4().hex[:10]}"
    yield name
    for sql in _CLEANUP_SQL:
        owner_sql(TENANT, sql, s=name)


@pytest.fixture
def engine(postgres_url: str) -> Iterator[Engine]:
    eng = create_engine(postgres_url, future=True, connect_args={"application_name": _SEED_APP})
    yield eng
    eng.dispose()


@pytest.fixture
def repo(engine: Engine) -> PostgresProcedureRepository:
    return PostgresProcedureRepository(engine)


@pytest.fixture
def service(repo: PostgresProcedureRepository) -> ProcedureService:
    return ProcedureService(repo, today=lambda: TODAY)


def _seed_dir(tmp_path: Path, slug: str) -> Path:
    (tmp_path / f"{slug}.yaml").write_text(_yaml(slug, "Seed title"), encoding="utf-8")
    return tmp_path


def _start(call: Any, *args: Any) -> tuple[Thread, list[object]]:
    """Run ``call(*args)`` in a thread; its return value or error lands in the list."""
    outcomes: list[object] = []

    def _worker() -> None:
        try:
            outcomes.append(call(*args))
        except Exception as exc:
            outcomes.append(exc)

    thread = Thread(target=_worker, daemon=True)
    thread.start()
    return thread, outcomes


def _wait_until_blocked(postgres_url: str, holder_pid: int) -> None:
    """Poll as the app role until a seed-engine session waits on a lock."""
    engine = create_engine(postgres_url, future=True, isolation_level="AUTOCOMMIT")
    try:
        deadline = time.monotonic() + _BLOCK_TIMEOUT_S
        with engine.connect() as monitor:
            while time.monotonic() < deadline:
                waiting = monitor.execute(
                    text(_BLOCKED_SQL), {"holder": holder_pid, "app": _SEED_APP}
                ).scalar_one()
                if waiting >= 1:
                    return
                time.sleep(_BLOCK_POLL_S)
    finally:
        engine.dispose()
    pytest.fail(f"the seed did not block on a procedure lock within {_BLOCK_TIMEOUT_S} s")


@contextmanager
def _holder_writes(engine: Engine, procedure: Procedure, actor: str) -> Iterator[tuple[Any, int]]:
    """Yield an open session that wrote *procedure* as *actor* uncommitted, and its backend pid."""
    with Session(engine) as session:
        session.connection(execution_options=ISOLATION)
        session.execute(procedures._SET_LOCK_TIMEOUT)
        pid = int(session.execute(text("SELECT pg_backend_pid()")).scalar_one())
        procedures._write(session, procedure, actor, only_if_owner=False, approved=True)
        yield session, pid


def _admin_writes(engine: Engine, procedure: Procedure) -> Any:
    """The holder session as the admin."""
    return _holder_writes(engine, procedure, ADMIN)


def _commit_when_blocked(
    postgres_url: str,
    session: Any,
    pid: int,
    thread: Thread,
) -> None:
    """Barrier: wait until the thread waits on the lock, then commit the holder."""
    try:
        _wait_until_blocked(postgres_url, pid)
        assert thread.is_alive()
        session.commit()
    finally:
        if session.in_transaction():
            session.rollback()
        thread.join(timeout=_JOIN_TIMEOUT_S)
        assert not thread.is_alive()


def _run_seed(directory: Path, service: ProcedureService) -> SeedReport:
    return seed(directory, service, TODAY)


def _race_seed(
    engine: Engine,
    postgres_url: str,
    service: ProcedureService,
    directory: Path,
    admin_procedure: Procedure,
) -> SeedReport:
    """Start the seed while the admin holds the lock, wait for it to block, then commit."""
    with _admin_writes(engine, admin_procedure) as (session, pid):
        thread, outcomes = _start(_run_seed, directory, service)
        try:
            # The pg_stat_activity poll is the barrier: it proves the seed waits on the lock.
            _wait_until_blocked(postgres_url, pid)
            assert thread.is_alive()  # the barrier saw the seed waiting before the commit
            session.commit()
        finally:
            if session.in_transaction():
                session.rollback()
            thread.join(timeout=_JOIN_TIMEOUT_S)
            assert not thread.is_alive()
    (outcome,) = outcomes
    assert isinstance(outcome, SeedReport), outcome
    return outcome


def test_race_on_an_existing_slug_keeps_the_admin_revision(
    engine: Engine,
    repo: PostgresProcedureRepository,
    service: ProcedureService,
    postgres_url: str,
    tmp_path: Path,
    slug: str,
) -> None:
    directory = _seed_dir(tmp_path, slug)
    assert seed(directory, service, TODAY).skipped == 0

    report = _race_seed(engine, postgres_url, service, directory, _procedure(slug, "Admin title"))

    assert report.skipped == 1
    assert report.results == ()
    newest = repo.list_revisions(slug, 1)[0]
    assert (newest.revision, newest.actor) == (2, ADMIN)
    # QA-026: the reader page reads repo.get() unchanged; it shows the admin content and revision.
    stored = repo.get(slug)
    assert stored is not None
    assert stored.title == "Admin title"
    assert stored.revision == 2


def test_qa_010_seed_commits_first_then_the_admin_writes_next(
    engine: Engine,
    repo: PostgresProcedureRepository,
    service: ProcedureService,
    postgres_url: str,
    tmp_path: Path,
    slug: str,
) -> None:
    seed(_seed_dir(tmp_path, slug), service, TODAY)
    admin_procedure = _procedure(slug, "Admin title")
    with _holder_writes(engine, _procedure(slug, "Seed title 2"), SEED_ACTOR) as (session, pid):
        thread, outcomes = _start(partial(repo.save, approved=True), admin_procedure, ADMIN)
        _commit_when_blocked(postgres_url, session, pid, thread)
    (outcome,) = outcomes
    assert not isinstance(outcome, Exception), outcome

    revisions = repo.list_revisions(slug, 10)
    assert [(r.revision, r.actor) for r in revisions] == [
        (3, ADMIN),
        (2, SEED_ACTOR),
        (1, SEED_ACTOR),
    ]
    stored = repo.get(slug)
    assert stored is not None
    assert (stored.title, stored.revision) == ("Admin title", 3)


def test_qa_011_two_seed_runs_on_a_new_slug_write_one_revision(
    engine: Engine,
    repo: PostgresProcedureRepository,
    service: ProcedureService,
    postgres_url: str,
    tmp_path: Path,
    slug: str,
    owner_sql: OwnerSql,
) -> None:
    directory = _seed_dir(tmp_path, slug)
    with _holder_writes(engine, _procedure(slug, "Seed title"), SEED_ACTOR) as (session, pid):
        thread, outcomes = _start(_run_seed, directory, service)
        _commit_when_blocked(postgres_url, session, pid, thread)
    (outcome,) = outcomes
    assert isinstance(outcome, SeedReport), outcome

    assert outcome.skipped == 0
    assert [r.changed for r in outcome.results] == [False]
    assert int(owner_sql(TENANT, _COUNT_SQL, s=slug)[0][0]) == 1
    assert [r.revision for r in repo.list_revisions(slug, 10)] == [1]


def test_qa_016_production_lock_timeout_fails_after_about_five_seconds(
    engine: Engine,
    repo: PostgresProcedureRepository,
    slug: str,
) -> None:
    """The real LOCK_TIMEOUT (no patch): a lock that is never released fails the import."""
    with _admin_writes(engine, _procedure(slug, "Admin title")) as (session, _pid):
        started = time.monotonic()
        try:
            with pytest.raises(ProcedureStoreError):
                repo.save(_procedure(slug, "Other title"), "other@example.test", approved=True)
            elapsed = time.monotonic() - started
        finally:
            session.rollback()
    assert 4.0 <= elapsed < 10.0


def test_race_on_a_new_slug_keeps_the_admin_revision(
    engine: Engine,
    repo: PostgresProcedureRepository,
    service: ProcedureService,
    postgres_url: str,
    tmp_path: Path,
    slug: str,
) -> None:
    directory = _seed_dir(tmp_path, slug)

    report = _race_seed(engine, postgres_url, service, directory, _procedure(slug, "Admin title"))

    assert report.skipped == 1
    assert report.results == ()
    newest = repo.list_revisions(slug, 1)[0]
    assert (newest.revision, newest.actor) == (1, ADMIN)
    stored = repo.get(slug)
    assert stored is not None
    assert stored.title == "Admin title"


def test_negative_control_the_old_order_overwrites_the_admin_revision(
    engine: Engine,
    repo: PostgresProcedureRepository,
    service: ProcedureService,
    tmp_path: Path,
    slug: str,
) -> None:
    """Check first, admin commits, then write without the flag: the race loses data."""
    directory = _seed_dir(tmp_path, slug)
    seed(directory, service, TODAY)
    seed_procedure = _procedure(slug, "Seed title")
    assert repo.list_revisions(slug, 1)[0].actor == SEED_ACTOR  # the old read: seed owns it

    with _admin_writes(engine, _procedure(slug, "Admin title")) as (session, _pid):
        session.commit()
    repo.save(seed_procedure, SEED_ACTOR, only_if_owner=False, approved=True)

    stored = repo.get(slug)
    assert stored is not None
    assert stored.model_dump(exclude={"revision"}) == seed_procedure.model_dump(
        exclude={"revision"}
    )
    assert repo.list_revisions(slug, 1)[0].actor == SEED_ACTOR
    revisions = repo.list_revisions(slug, 10)
    assert [r.actor for r in revisions] == [SEED_ACTOR, ADMIN, SEED_ACTOR]


def test_lock_timeout_stops_the_seed_and_changes_nothing(
    engine: Engine,
    service: ProcedureService,
    owner_sql: OwnerSql,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    slug: str,
) -> None:
    monkeypatch.setattr(procedures, "_SET_LOCK_TIMEOUT", text("SET LOCAL lock_timeout = '200ms'"))
    directory = _seed_dir(tmp_path, slug)
    seed(directory, service, TODAY)

    with _admin_writes(engine, _procedure(slug, "Admin title")) as (session, _pid):
        with pytest.raises(SeedError, match=f"{slug}.yaml"):
            seed(directory, service, TODAY)
        session.rollback()

    assert int(owner_sql(TENANT, _COUNT_SQL, s=slug)[0][0]) == 1
    assert owner_sql(TENANT, _NEWEST_ACTOR_SQL, s=slug)[0][0] == SEED_ACTOR

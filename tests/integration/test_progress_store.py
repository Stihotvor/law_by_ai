"""``procedure_progress``: store, tenant and user leak tests, purge and migration.

A scratch database at head holds the data. The owner ``lawbyai_owner`` sets up tenants
and users and counts rows. The stores and every assertion on rights run as
``lawbyai_app``. Skipped if PostgreSQL is unreachable.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from factories.scratch_db import ScratchDb, scratch_database, tenant_sql
from sqlalchemy import Engine, create_engine
from sqlalchemy.exc import DBAPIError

from core.procedures import Procedure
from core.progress import ProgressStoreError
from core.security import PrincipalRequiredError, tenant_context
from plugins.relational_db.procedures import PostgresProcedureRepository
from plugins.relational_db.progress import PostgresProgressStore
from tasks import purge  # noqa: F401  (registers the purge tasks)
from tasks.celery_app import PURGE_EXPIRED_PROGRESS, app

pytestmark = pytest.mark.integration

REPO_ROOT = Path(__file__).resolve().parents[2]
REVISION = "d4c8a1e97f36"
INSUFFICIENT_PRIVILEGE = "42501"
FOREIGN_KEY_VIOLATION = "23503"
INVALID_PARAMETER = "22023"
CHECK_VIOLATION = "23514"
ACTOR = "admin@example.com"

INSERT_TENANT = "INSERT INTO tenants (id, name) VALUES (:id, 'progress test')"
INSERT_USER = (
    "INSERT INTO users (id, tenant_id, email, password_hash, role, name, is_active) "
    "VALUES (:id, :tid, :email, 'h', 'user', '', true)"
)
INSERT_TICK = (
    "INSERT INTO procedure_progress (tenant_id, user_id, procedure_id, step_key, revision, "
    "confirmed_at) SELECT :tid, :uid, id, :key, :rev, now() - make_interval(days => :age) "
    "FROM procedure WHERE slug = :slug"
)
COUNT = "SELECT count(*) FROM procedure_progress"
CATALOG_TABLE = """
    SELECT c.relrowsecurity, c.relforcerowsecurity,
           pg_get_expr(p.polqual, p.polrelid), pg_get_expr(p.polwithcheck, p.polrelid)
    FROM pg_class c JOIN pg_policy p ON p.polrelid = c.oid
    WHERE c.oid = 'public.procedure_progress'::regclass
"""
CATALOG_FUNCTION = """
    SELECT p.prosecdef, p.proowner::regrole::text, p.proconfig, p.proacl::text
    FROM pg_proc p WHERE p.oid = 'public.purge_expired_progress(integer, integer)'::regprocedure
"""
POLICY_EXPRESSION = (
    "((tenant_id)::text = NULLIF(current_setting('app.current_tenant'::text, true), ''::text))"
)


def _alembic_config() -> Config:
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(REPO_ROOT / "migrations"))
    return cfg


def _sqlstate(error: DBAPIError) -> str | None:
    return getattr(error.orig, "sqlstate", None)


class World:
    """A scratch database: tenants, users, procedures and row counts."""

    def __init__(self, db: ScratchDb, engine: Engine) -> None:
        self.db = db
        self.repository = PostgresProcedureRepository(engine)

    def tenant(self, users: int = 1) -> tuple[str, list[str]]:
        tid = f"t-{uuid.uuid4().hex[:10]}"
        tenant_sql(self.db.owner_url, tid, INSERT_TENANT, id=tid)
        ids = [f"u-{uuid.uuid4().hex[:10]}" for _ in range(users)]
        for uid in ids:
            email = f"{uid}@x.pl"
            tenant_sql(self.db.owner_url, tid, INSERT_USER, id=uid, tid=tid, email=email)
        return tid, ids

    def procedure(self, *keys: str, slug: str | None = None, text: str = "Go there") -> str:
        """Import a procedure with one step per key; a known *slug* gets a new revision."""
        slug = slug or f"p-{uuid.uuid4().hex[:10]}"
        step = {
            "text": text,
            "source_url": "https://example.gov.pl/",
            "last_checked": "2026-12-01",
            "verify_with_office": "Call",
        }
        steps = [{"key": key, **step} for key in keys]
        content = {"schema_version": 1, "slug": slug, "title": "T", "steps": steps}
        self.repository.save(Procedure.model_validate(content), ACTOR, approved=True)
        return slug

    def tick(self, tenant: str, user: str, slug: str, key: str, age: int) -> None:
        """Insert a tick *age* days old as the owner."""
        params = {"tid": tenant, "uid": user, "slug": slug, "key": key, "rev": 1, "age": age}
        tenant_sql(self.db.owner_url, tenant, INSERT_TICK, **params)

    def count(self, tenant: str) -> int:
        return int(tenant_sql(self.db.owner_url, tenant, COUNT)[0][0])


@pytest.fixture(scope="module")
def scratch() -> Iterator[ScratchDb]:
    with scratch_database("progress") as db, pytest.MonkeyPatch.context() as mp:
        mp.setenv("POSTGRES_URL", db.app_url)
        mp.setenv("POSTGRES_OWNER_URL", db.owner_url)
        mp.setenv("ANSWER_RETENTION_DAYS", "90")
        command.upgrade(_alembic_config(), "head")
        yield db


@pytest.fixture
def engine(scratch: ScratchDb) -> Iterator[Engine]:
    eng = create_engine(scratch.app_url, future=True)
    try:
        yield eng
    finally:
        eng.dispose()


@pytest.fixture
def world(scratch: ScratchDb, engine: Engine) -> World:
    return World(scratch, engine)


@pytest.fixture
def store(engine: Engine) -> PostgresProgressStore:
    return PostgresProgressStore(engine)


# --- round trips ----------------------------------------------------------------------


def test_tick_list_and_untick(store: PostgresProgressStore, world: World) -> None:
    tenant, (user,) = world.tenant()
    slug = world.procedure("one", "two")
    with tenant_context(tenant):
        assert store.confirm(user, slug, "one", 1) is True
        assert store.confirm(user, slug, "two", 1) is True
        progress = store.list_for_user(user)
        assert set(progress) == {slug}
        assert {key: tick.revision for key, tick in progress[slug].items()} == {"one": 1, "two": 1}
        store.withdraw(user, slug, "one")
        store.withdraw(user, slug, "one")  # a missing tick is not an error
        assert set(store.list_for_user(user)[slug]) == {"two"}
        store.withdraw(user, slug, "two")
        assert store.list_for_user(user) == {}


def test_a_new_store_reads_the_ticks_of_an_old_one(
    scratch: ScratchDb, store: PostgresProgressStore, world: World
) -> None:
    """The ticks do not depend on the session, so a new login sees them."""
    tenant, (user,) = world.tenant()
    slug = world.procedure("one")
    with tenant_context(tenant):
        store.confirm(user, slug, "one", 1)
        other = create_engine(scratch.app_url, future=True)
        try:
            assert set(PostgresProgressStore(other).list_for_user(user)[slug]) == {"one"}
        finally:
            other.dispose()


def test_repeated_tick_keeps_the_first_time(store: PostgresProgressStore, world: World) -> None:
    tenant, (user,) = world.tenant()
    slug = world.procedure("one")
    with tenant_context(tenant):
        store.confirm(user, slug, "one", 1)
        first = store.list_for_user(user)[slug]["one"]
        assert store.confirm(user, slug, "one", 1) is True
        assert store.list_for_user(user)[slug]["one"] == first
    assert world.count(tenant) == 1


def test_newest_procedure_is_first(store: PostgresProgressStore, world: World) -> None:
    tenant, (user,) = world.tenant()
    old, new = world.procedure("one", "two"), world.procedure("one", "two")
    world.tick(tenant, user, old, "one", 5)
    world.tick(tenant, user, new, "one", 9)
    world.tick(tenant, user, new, "two", 1)
    with tenant_context(tenant):
        assert list(store.list_for_user(user)) == [new, old]


# --- a new procedure revision -----------------------------------------------------------


def test_import_never_fails_and_keeps_the_ticks(store: PostgresProgressStore, world: World) -> None:
    tenant, (user,) = world.tenant()
    slug = world.procedure("one", "two")
    with tenant_context(tenant):
        store.confirm(user, slug, "one", 1)
        store.confirm(user, slug, "two", 1)
        world.procedure("one", "three", slug=slug, text="New text")
        ticks = store.list_for_user(user)[slug]
        assert {key: tick.revision for key, tick in ticks.items()} == {"one": 1, "two": 1}

        assert store.confirm(user, slug, "one", 1) is False  # the page showed the old revision
        assert store.confirm(user, slug, "two", 2) is False  # the step is gone
        assert store.confirm(user, slug, "one", 2) is True  # replaces the old tick
        assert store.list_for_user(user)[slug]["one"].revision == 2
        store.withdraw(user, slug, "two")  # a tick of a removed step can still go
    assert world.count(tenant) == 1


def test_unknown_procedure_is_not_ticked(store: PostgresProgressStore, world: World) -> None:
    tenant, (user,) = world.tenant()
    with tenant_context(tenant):
        assert store.confirm(user, "no-such-procedure", "one", 1) is False
    assert world.count(tenant) == 0


# --- leak tests ---------------------------------------------------------------------------


def test_another_tenant_and_another_user_see_and_change_nothing(
    store: PostgresProgressStore, world: World
) -> None:
    a, (owner, colleague) = world.tenant(users=2)
    b, (foreign,) = world.tenant()
    slug = world.procedure("one")
    with tenant_context(a):
        store.confirm(owner, slug, "one", 1)
        assert store.list_for_user(colleague) == {}
        store.withdraw(colleague, slug, "one")
    with tenant_context(b):
        assert store.list_for_user(owner) == {}  # a known foreign user id does not help
        assert store.list_for_user(foreign) == {}
        store.withdraw(owner, slug, "one")
    assert (world.count(a), world.count(b)) == (1, 0)


def test_rls_alone_hides_and_protects_the_rows(
    scratch: ScratchDb, store: PostgresProgressStore, world: World
) -> None:
    """Raw SQL as the app role, with no filter of the store."""
    a, (owner,) = world.tenant()
    b, _ = world.tenant()
    slug = world.procedure("one")
    with tenant_context(a):
        store.confirm(owner, slug, "one", 1)
    for tenant in (b, ""):
        assert tenant_sql(scratch.app_url, tenant, COUNT)[0][0] == 0
        tenant_sql(scratch.app_url, tenant, "DELETE FROM procedure_progress")
        params = {"tid": a, "uid": owner, "slug": slug, "key": "two", "rev": 1, "age": 0}
        with pytest.raises(DBAPIError) as info:
            tenant_sql(scratch.app_url, tenant, INSERT_TICK, **params)
        assert _sqlstate(info.value) == INSUFFICIENT_PRIVILEGE
    assert world.count(a) == 1


def test_user_of_another_tenant_is_refused_by_the_key(
    store: PostgresProgressStore, world: World, caplog: pytest.LogCaptureFixture
) -> None:
    a, _ = world.tenant()
    _b, (foreign,) = world.tenant()
    slug = world.procedure("one")
    with (
        caplog.at_level(logging.DEBUG),
        tenant_context(a),
        pytest.raises(ProgressStoreError) as info,
    ):
        store.confirm(foreign, slug, "one", 1)
    assert info.value.sqlstate == FOREIGN_KEY_VIOLATION
    assert info.value.__cause__ is None
    assert foreign not in caplog.text
    assert world.count(a) == 0


def test_no_tenant_reads_nothing_and_writes_raise(
    store: PostgresProgressStore, world: World
) -> None:
    _tenant, (user,) = world.tenant()
    with tenant_context(None):
        assert store.list_for_user(user) == {}
        with pytest.raises(PrincipalRequiredError):
            store.confirm(user, "slug", "one", 1)
        with pytest.raises(PrincipalRequiredError):
            store.withdraw(user, "slug", "one")


@pytest.mark.parametrize(
    "sql", ["UPDATE procedure_progress SET revision = 9", "TRUNCATE procedure_progress"]
)
def test_app_role_cannot_update_or_truncate(scratch: ScratchDb, world: World, sql: str) -> None:
    tenant, _ = world.tenant()
    with pytest.raises(DBAPIError) as info:
        tenant_sql(scratch.app_url, tenant, sql)
    assert _sqlstate(info.value) == INSUFFICIENT_PRIVILEGE


@pytest.mark.parametrize(("key", "revision"), [("Not Kebab", 1), ("one", 0)])
def test_checks_refuse_bad_values(
    scratch: ScratchDb, world: World, key: str, revision: int
) -> None:
    tenant, (user,) = world.tenant()
    slug = world.procedure("one")
    params = {"tid": tenant, "uid": user, "slug": slug, "key": key, "rev": revision, "age": 0}
    with pytest.raises(DBAPIError) as info:
        tenant_sql(scratch.app_url, tenant, INSERT_TICK, **params)
    assert _sqlstate(info.value) == CHECK_VIOLATION


def test_catalog_rls_and_function(scratch: ScratchDb) -> None:
    enabled, forced, using, check = tuple(tenant_sql(scratch.app_url, "", CATALOG_TABLE)[0])
    assert (enabled, forced, using, check) == (True, True, POLICY_EXPRESSION, POLICY_EXPRESSION)
    secdef, owner, config, acl = tuple(tenant_sql(scratch.app_url, "", CATALOG_FUNCTION)[0])
    assert (secdef, owner) == (True, "lawbyai_auth")
    assert sorted(config) == ["lock_timeout=5s", "search_path=pg_catalog, pg_temp"]
    assert acl == "{lawbyai_auth=X/lawbyai_auth,lawbyai_app=X/lawbyai_auth}"


# --- retention ------------------------------------------------------------------------------


@pytest.mark.usefixtures("eager_celery")
def test_task_purges_idle_checklists_of_every_tenant(world: World) -> None:
    a, (idle, active) = world.tenant(users=2)
    b, (other,) = world.tenant()
    slug = world.procedure("one", "two")
    for tenant, user in ((a, idle), (b, other)):
        world.tick(tenant, user, slug, "one", 200)
        world.tick(tenant, user, slug, "two", 91)
    # The last tick is 89 days old, so the whole checklist stays, also its old tick.
    world.tick(a, active, slug, "one", 200)
    world.tick(a, active, slug, "two", 89)

    assert app.tasks[PURGE_EXPIRED_PROGRESS].delay().get() == 4

    assert (world.count(a), world.count(b)) == (2, 0)


def test_purge_honors_the_batch(store: PostgresProgressStore, world: World) -> None:
    tenant, (user,) = world.tenant()
    slug = world.procedure("one", "two", "three")
    for key in ("one", "two", "three"):
        world.tick(tenant, user, slug, key, 400)
    assert store.purge_expired(90, 2) == 2
    assert store.purge_expired(90, 2) == 1
    assert world.count(tenant) == 0


@pytest.mark.parametrize(("days", "batch"), [(29, 10), (90, 0), (90, 10001)])
def test_purge_refuses_bad_arguments(store: PostgresProgressStore, days: int, batch: int) -> None:
    with pytest.raises(ProgressStoreError) as info:
        store.purge_expired(days, batch)
    assert (info.value.operation, info.value.sqlstate) == ("purge_expired", INVALID_PARAMETER)


# --- migration --------------------------------------------------------------------------------


@pytest.fixture
def migrating(monkeypatch: pytest.MonkeyPatch) -> Iterator[ScratchDb]:
    with scratch_database("progmig") as db:
        monkeypatch.setenv("POSTGRES_URL", db.app_url)
        monkeypatch.setenv("POSTGRES_OWNER_URL", db.owner_url)
        command.upgrade(_alembic_config(), REVISION)
        yield db


def _exists(url: str) -> Any:
    return tenant_sql(url, "", "SELECT to_regclass('public.procedure_progress') IS NOT NULL")[0][0]


def test_downgrade_and_upgrade_pass(migrating: ScratchDb) -> None:
    cfg = _alembic_config()
    assert _exists(migrating.app_url) is True
    command.downgrade(cfg, f"{REVISION}-1")
    assert _exists(migrating.app_url) is False
    command.upgrade(cfg, REVISION)
    assert _exists(migrating.app_url) is True


def test_downgrade_with_rows_raises_and_keeps_the_table(migrating: ScratchDb) -> None:
    # The import needs the schema at head. The step back down keeps its rows.
    command.upgrade(_alembic_config(), "head")
    engine = create_engine(migrating.app_url, future=True)
    try:
        world = World(migrating, engine)
        tenant, (user,) = world.tenant()
        world.tick(tenant, user, world.procedure("one"), "one", 1)
    finally:
        engine.dispose()
    command.downgrade(_alembic_config(), REVISION)
    with pytest.raises(RuntimeError, match="procedure_progress holds 1 rows"):
        command.downgrade(_alembic_config(), f"{REVISION}-1")
    assert world.count(tenant) == 1
    assert tuple(tenant_sql(migrating.app_url, "", CATALOG_TABLE)[0])[:2] == (True, True)

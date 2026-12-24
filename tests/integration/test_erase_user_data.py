"""Erasure of the stored data of one user against a live PostgreSQL.

A scratch database at head holds two tenants with two users and one admin each. Every user
has an answer with a citation and a ticked step. The store runs as ``lawbyai_app``; the
owner sets up rows and counts them. Skipped if PostgreSQL is unreachable.
"""

from __future__ import annotations

import threading
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from factories.scratch_db import ScratchDb, scratch_database, tenant_sql
from fakes.users import ADMIN_PASSWORD, FakeLimiter
from sqlalchemy import create_engine, text

from core.security import (
    PrincipalRequiredError,
    RequestPrincipal,
    hash_password,
    principal_context,
    tenant_context,
)
from core.users import StepUpFailedError, UserNotFoundError, UserService, erase_own_data
from plugins.relational_db.postgres import PostgreSQLStore

pytestmark = [pytest.mark.integration, pytest.mark.security]

REPO_ROOT = Path(__file__).resolve().parents[2]
REVISION = "c7e2b95a4d18"
PREVIOUS_REVISION = "d4c8a1e97f36"
SLUG = "erase-test"
QUESTION = "a private question"
INSERT_TENANT = "INSERT INTO tenants (id, name) VALUES (:id, 'erase test')"
INSERT_USER = (
    "INSERT INTO users (id, tenant_id, email, password_hash, role, name, is_active) "
    "VALUES (:id, :tid, :email, :hash, :role, '', true)"
)
INSERT_PROCEDURE = (
    "INSERT INTO procedure (slug, title, schema_version, revision) "
    "VALUES (:slug, 't', 1, 1) ON CONFLICT (slug) DO NOTHING"
)
INSERT_ANSWER = (
    "INSERT INTO answer (id, tenant_id, user_id, question, kind, confidence, notice) "
    "VALUES (:id, :tid, :uid, :question, 'answer', 0.9, 'n')"
)
INSERT_CITATION = (
    "INSERT INTO citation (answer_id, tenant_id, position, source_url, quote, confidence) "
    "VALUES (:aid, :tid, 0, 'https://example.invalid/', 'q', 0.9)"
)
INSERT_TICK = (
    "INSERT INTO procedure_progress (tenant_id, user_id, procedure_id, step_key, revision) "
    "SELECT :tid, :uid, id, 'one', 1 FROM procedure WHERE slug = :slug"
)
COUNT_ROWS = (
    "SELECT (SELECT count(*) FROM answer WHERE user_id = :uid), "
    "(SELECT count(*) FROM citation c JOIN answer a ON a.id = c.answer_id WHERE a.user_id = :uid), "
    "(SELECT count(*) FROM procedure_progress WHERE user_id = :uid)"
)
AUDIT = "SELECT * FROM admin_action_audit WHERE action = 'erase_user_data' AND target_id = :uid"
STORED = (1, 1, 1)
NOTHING = (0, 0, 0)


class _Limiter:
    """Fails on a hit: an erasure must not use the create or the reset limit."""

    def hit(self, actor_id: str) -> bool:
        raise AssertionError("an erasure uses no limiter of another action")


@dataclass(frozen=True)
class Side:
    """One tenant: an admin and two users, each with stored data."""

    tenant: str
    admin: str
    user: str
    other: str


def _alembic_config() -> Config:
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(REPO_ROOT / "migrations"))
    return cfg


def _email(user_id: str) -> str:
    return f"{user_id}@x.pl"


class World:
    def __init__(self, db: ScratchDb, store: PostgreSQLStore) -> None:
        self.db = db
        self.store = store
        self.hash = hash_password(ADMIN_PASSWORD)

    def sql(self, tenant: str, sql: str, **params: object) -> list[tuple[object, ...]]:
        rows = tenant_sql(self.db.owner_url, tenant, sql, **params)
        return [tuple(row) for row in rows]

    def add_data(self, tenant: str, user: str) -> None:
        answer = uuid.uuid4()
        self.sql(tenant, INSERT_ANSWER, id=answer, tid=tenant, uid=user, question=QUESTION)
        self.sql(tenant, INSERT_CITATION, aid=answer, tid=tenant)
        self.sql(tenant, INSERT_TICK, tid=tenant, uid=user, slug=SLUG)

    def side(self) -> Side:
        tenant = f"t-{uuid.uuid4().hex[:10]}"
        self.sql(tenant, INSERT_TENANT, id=tenant)
        self.sql(tenant, INSERT_PROCEDURE, slug=SLUG)
        ids = [f"u-{uuid.uuid4().hex[:10]}" for _ in range(3)]
        for uid, role in zip(ids, ("admin", "user", "user"), strict=True):
            self.sql(
                tenant,
                INSERT_USER,
                id=uid,
                tid=tenant,
                email=_email(uid),
                role=role,
                hash=self.hash,
            )
            self.add_data(tenant, uid)
        return Side(tenant, *ids)

    def rows(self, tenant: str, user: str) -> tuple[object, ...]:
        return self.sql(tenant, COUNT_ROWS, uid=user)[0]

    def audit(self, tenant: str, user: str) -> list[tuple[object, ...]]:
        return self.sql(tenant, AUDIT, uid=user)

    def admin_erase(
        self,
        tenant: str,
        actor: str,
        target: str,
        role: str = "admin",
        own: str = ADMIN_PASSWORD,
    ) -> bool:
        """Erase through ``UserService``, as the Users page does."""
        service = UserService(self.store, _Limiter(), _Limiter(), FakeLimiter())
        with tenant_context(tenant), principal_context(RequestPrincipal(_email(actor), role)):
            return service.erase_user_data(target, admin_password=own)

    def own_erase(self, tenant: str, user: str) -> bool:
        with tenant_context(tenant), principal_context(RequestPrincipal(_email(user), "user")):
            return erase_own_data(self.store)


@pytest.fixture(scope="module")
def world() -> Iterator[World]:
    with scratch_database("erase") as db, pytest.MonkeyPatch.context() as mp:
        mp.setenv("POSTGRES_URL", db.app_url)
        mp.setenv("POSTGRES_OWNER_URL", db.owner_url)
        mp.setenv("BCRYPT_ROUNDS", "4")
        command.upgrade(_alembic_config(), "head")
        store = PostgreSQLStore()
        store.initialize()
        try:
            yield World(db, store)
        finally:
            store.close()


def _only_erased(world: World, side: Side, foreign: Side, erased: str) -> None:
    """Everything of *erased* is gone; every other user of both tenants keeps their rows."""
    for s in (side, foreign):
        for uid in (s.admin, s.user, s.other):
            assert world.rows(s.tenant, uid) == (NOTHING if uid == erased else STORED), uid


def test_user_erases_own_data_only(world: World) -> None:
    side, foreign = world.side(), world.side()
    assert world.own_erase(side.tenant, side.user) is True
    _only_erased(world, side, foreign, side.user)
    sql = "SELECT count(*) FROM citation WHERE tenant_id = :t"
    assert world.sql(side.tenant, sql, t=side.tenant) == [(2,)]


def test_admin_erases_another_user_only(world: World) -> None:
    side, foreign = world.side(), world.side()
    assert world.admin_erase(side.tenant, side.admin, side.user) is True
    _only_erased(world, side, foreign, side.user)


def test_admin_erases_an_inactive_user(world: World) -> None:
    side = world.side()
    with tenant_context(side.tenant):
        world.store.deactivate_user(side.user, actor_id=side.admin)
    assert world.admin_erase(side.tenant, side.admin, side.user) is True
    assert world.rows(side.tenant, side.user) == NOTHING


@pytest.mark.parametrize("claimed_role", ["user", "admin"])
def test_user_cannot_erase_another_user(world: World, claimed_role: str) -> None:
    """Also with a forged admin role in the principal: the store checks the user row."""
    side = world.side()
    with pytest.raises(PrincipalRequiredError):
        world.admin_erase(side.tenant, side.user, side.other, claimed_role)
    with tenant_context(side.tenant), pytest.raises(PrincipalRequiredError):
        world.store.erase_user_data(side.other, actor_id=side.user)
    assert world.rows(side.tenant, side.other) == STORED
    assert world.audit(side.tenant, side.other) == []


def test_wrong_admin_password_erases_nothing(world: World) -> None:
    side = world.side()
    with pytest.raises(StepUpFailedError):
        world.admin_erase(side.tenant, side.admin, side.user, own="wrong-password-1")
    assert world.rows(side.tenant, side.user) == STORED
    assert world.audit(side.tenant, side.user) == []


def test_admin_cannot_erase_a_user_of_another_tenant(world: World) -> None:
    side, foreign = world.side(), world.side()
    with pytest.raises(UserNotFoundError):
        world.admin_erase(side.tenant, side.admin, foreign.user)
    assert world.rows(foreign.tenant, foreign.user) == STORED


def test_own_erase_needs_an_active_user_of_the_tenant(world: World) -> None:
    side, foreign = world.side(), world.side()
    with pytest.raises(PrincipalRequiredError):
        world.own_erase(side.tenant, foreign.user)
    with tenant_context(side.tenant):
        world.store.deactivate_user(side.user, actor_id=side.admin)
    with pytest.raises(PrincipalRequiredError):
        world.own_erase(side.tenant, side.user)
    assert world.rows(side.tenant, side.user) == STORED


def test_audit_names_actor_and_target_and_holds_no_content(world: World) -> None:
    side = world.side()
    world.admin_erase(side.tenant, side.admin, side.user)
    world.own_erase(side.tenant, side.other)
    for target, actor in ((side.user, side.admin), (side.other, side.other)):
        (row,) = world.audit(side.tenant, target)
        assert row[1:5] == (side.tenant, actor, "erase_user_data", target)
        assert QUESTION not in str(row)
        assert "@" not in str(row)


def test_second_erase_finds_nothing_and_adds_no_audit_row(world: World) -> None:
    side = world.side()
    assert world.own_erase(side.tenant, side.user) is True
    assert world.own_erase(side.tenant, side.user) is False
    assert len(world.audit(side.tenant, side.user)) == 1


def test_an_answer_saved_at_the_same_time_is_erased(world: World) -> None:
    """The erasure waits for an open insert of the user and then deletes that row too."""
    side = world.side()
    engine = create_engine(world.db.app_url, future=True)
    results: list[bool] = []
    eraser = threading.Thread(
        target=lambda: results.append(world.own_erase(side.tenant, side.user))
    )
    try:
        with engine.connect() as conn, conn.begin():
            conn.execute(
                text("SELECT set_config('app.current_tenant', :t, true)"), {"t": side.tenant}
            )
            params = {"id": uuid.uuid4(), "tid": side.tenant, "uid": side.user, "question": "late"}
            conn.execute(text(INSERT_ANSWER), params)
            eraser.start()
            eraser.join(timeout=1)
            assert eraser.is_alive()  # it waits for the user row
        eraser.join(timeout=10)
    finally:
        engine.dispose()
    assert results == [True]
    assert world.rows(side.tenant, side.user) == NOTHING


def test_downgrade_is_refused_with_an_erasure_row_and_passes_without() -> None:
    """Runs on its own scratch database: the module database stays at head."""
    with scratch_database("eraselow") as db, pytest.MonkeyPatch.context() as mp:
        mp.setenv("POSTGRES_URL", db.app_url)
        mp.setenv("POSTGRES_OWNER_URL", db.owner_url)
        cfg = _alembic_config()
        command.upgrade(cfg, REVISION)
        insert = (
            "INSERT INTO admin_action_audit (tenant_id, actor_id, action, target_id) "
            "VALUES ('t', 'a', :action, 'u')"
        )
        forced = "SELECT relforcerowsecurity FROM pg_class WHERE relname = 'admin_action_audit'"
        tenant_sql(db.owner_url, "t", insert, action="reset_password")
        command.downgrade(cfg, PREVIOUS_REVISION)
        assert tenant_sql(db.owner_url, "t", forced)[0][0] is True
        with pytest.raises(Exception, match="ck_admin_action_audit_action"):
            tenant_sql(db.owner_url, "t", insert, action="erase_user_data")
        command.upgrade(cfg, REVISION)
        tenant_sql(db.owner_url, "t", insert, action="erase_user_data")
        with pytest.raises(RuntimeError, match="erase_user_data"):
            command.downgrade(cfg, PREVIOUS_REVISION)
        assert tenant_sql(db.owner_url, "t", forced)[0][0] is True

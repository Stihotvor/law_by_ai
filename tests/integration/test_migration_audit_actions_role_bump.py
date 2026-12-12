"""Migration 845ec83746a4: six audit action names, session bump on role, guarded downgrade.

Marked ``integration``: runs Alembic against a scratch database (``mig315_<hex>``)
created by the test-only superuser and dropped afterwards. The owner migrates and
writes rows.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from factories.db_probe import can_connect
from factories.scratch_db import ScratchDb, scratch_database
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.sql.elements import TextClause

from config.settings import get_settings

pytestmark = pytest.mark.integration

PREVIOUS_REVISION = "a8d3f6b21c09"
NEW_REVISION = "845ec83746a4"
SIX = (
    "create_user",
    "deactivate_user",
    "activate_user",
    "promote_user",
    "demote_user",
    "reset_password",
)
REPO_ROOT = Path(__file__).resolve().parents[2]
INSERT_AUDIT = text(
    "INSERT INTO admin_action_audit (tenant_id, actor_id, action, target_id) "
    "VALUES ('t315', 'a', :action, 'u')"
)
INSERT_USER = text(
    "INSERT INTO users (id, tenant_id, email, password_hash, role, name, is_active) "
    "VALUES ('u315', 't315', 'u315@example.com', 'x', 'user', 'U', true)"
)
TRIGGER_DEF = (
    "SELECT pg_get_triggerdef(oid) FROM pg_trigger WHERE tgname = 'trg_users_session_version'"
)
FORCE_RLS = "SELECT relforcerowsecurity FROM pg_class WHERE relname = 'admin_action_audit'"
CHECK_DEF = (
    "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
    "WHERE conname = 'ck_admin_action_audit_action'"
)
VERSION = text("SELECT session_version FROM users WHERE id = 'u315'")
SET_TENANT = text("SELECT set_config('app.current_tenant', 't315', true)")
SKIP_CHECK = text("SELECT set_config('app.skip_last_admin_check', 'on', true)")


def _alembic_config() -> Config:
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(REPO_ROOT / "migrations"))
    return cfg


@pytest.fixture(scope="module")
def scratch() -> Iterator[ScratchDb]:
    """Throwaway database; the env URLs point at it."""
    if not can_connect(get_settings().postgres_url):
        pytest.skip("PostgreSQL unavailable")
    with scratch_database("mig315") as db, pytest.MonkeyPatch.context() as mp:
        mp.setenv("POSTGRES_URL", db.app_url)
        mp.setenv("POSTGRES_OWNER_URL", db.owner_url)
        yield db


@pytest.fixture
def owner(scratch: ScratchDb) -> Iterator[Engine]:
    """Owner engine at the new revision with a tenant and no audit rows or users."""
    cfg = _alembic_config()
    command.upgrade(cfg, NEW_REVISION)
    eng = create_engine(scratch.owner_url, future=True)
    with eng.begin() as conn:
        conn.execute(SET_TENANT)
        conn.execute(text("DELETE FROM users WHERE tenant_id = 't315'"))
        conn.execute(text("ALTER TABLE admin_action_audit NO FORCE ROW LEVEL SECURITY"))
        conn.execute(text("DELETE FROM admin_action_audit"))
        conn.execute(text("ALTER TABLE admin_action_audit FORCE ROW LEVEL SECURITY"))
        conn.execute(
            text("INSERT INTO tenants (id, name) VALUES ('t315', 'mig') ON CONFLICT DO NOTHING")
        )
    yield eng
    eng.dispose()
    command.upgrade(cfg, "head")


def _scalar(engine: Engine, sql: str) -> object:
    with engine.connect() as conn:
        return conn.execute(text(sql)).scalar_one()


def _insert_audit(engine: Engine, action: str) -> None:
    with engine.begin() as conn:
        conn.execute(SET_TENANT)
        conn.execute(INSERT_AUDIT, {"action": action})


DEACTIVATE_U315 = text("UPDATE users SET is_active = false WHERE id = 'u315'")
PROMOTE_U315 = text("UPDATE users SET role = 'admin' WHERE id = 'u315'")


def _update_user(engine: Engine, statement: TextClause) -> int:
    with engine.begin() as conn:
        conn.execute(SET_TENANT)
        conn.execute(SKIP_CHECK)
        conn.execute(statement)
        return int(conn.execute(VERSION).scalar_one())


def test_upgrade_accepts_exactly_six_action_names(owner: Engine) -> None:
    for action in SIX:
        _insert_audit(owner, action)

    with pytest.raises(IntegrityError, match="ck_admin_action_audit_action"):
        _insert_audit(owner, "seventh_name")


def test_trigger_fires_on_role(owner: Engine) -> None:
    assert "role" in str(_scalar(owner, TRIGGER_DEF))


def test_session_version_bumps_once_per_real_change(owner: Engine) -> None:
    with owner.begin() as conn:
        conn.execute(SET_TENANT)
        conn.execute(INSERT_USER)
        conn.execute(text("UPDATE users SET session_version = 1 WHERE id = 'u315'"))

    assert _update_user(owner, DEACTIVATE_U315) == 2
    assert _update_user(owner, PROMOTE_U315) == 3
    assert _update_user(owner, PROMOTE_U315) == 3


def test_downgrade_without_new_rows(owner: Engine) -> None:
    _insert_audit(owner, "create_user")

    command.downgrade(_alembic_config(), PREVIOUS_REVISION)

    definition = str(_scalar(owner, CHECK_DEF))
    assert "'create_user'" in definition
    assert "'deactivate_user'" in definition
    for name in SIX[2:]:
        assert f"'{name}'" not in definition
    trigger = str(_scalar(owner, TRIGGER_DEF))
    assert "is_active" in trigger
    assert "password_hash" in trigger
    assert "role" not in trigger
    assert _scalar(owner, FORCE_RLS) is True


def test_downgrade_is_refused_with_a_new_action_row(owner: Engine) -> None:
    _insert_audit(owner, "promote_user")

    with pytest.raises(RuntimeError, match="new actions"):
        command.downgrade(_alembic_config(), PREVIOUS_REVISION)

    assert "promote_user" in str(_scalar(owner, CHECK_DEF))
    assert "role" in str(_scalar(owner, TRIGGER_DEF))
    assert _scalar(owner, FORCE_RLS) is True


def test_one_head_and_its_parent() -> None:
    script = ScriptDirectory.from_config(_alembic_config())
    assert len(script.get_heads()) == 1
    assert script.get_revision(NEW_REVISION).down_revision == PREVIOUS_REVISION  # type: ignore[union-attr]

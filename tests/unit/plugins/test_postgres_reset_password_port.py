"""``PostgreSQLStore.reset_password`` with a scripted fake session.

Unit tests: check order, lock shape and transaction handling without a database.
The real queries and the trigger run in ``tests/integration/test_user_store_reset_password.py``.
"""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy.exc import OperationalError

from core.security import PrincipalRequiredError, tenant_context
from core.users.errors import SelfPasswordResetError, UserNotFoundError
from plugins.relational_db import user_store
from plugins.relational_db.postgres import PostgreSQLStore
from unit.plugins.test_postgres_deactivate_port import (
    ACTOR,
    TENANT,
    FakeSession,
    MakeStore,
    _params,
    _sql,
)
from unit.plugins.test_postgres_deactivate_port import store_with as _store_with

store_with = _store_with

NEW_HASH = "$2b$12$new-hash"


def _reset(store: PostgreSQLStore, user_id: str, actor_id: str = ACTOR) -> bool:
    with tenant_context(TENANT):
        return store.reset_password(user_id, NEW_HASH, actor_id=actor_id)


def _changed_results() -> list[list[Any]]:
    return [["user"], [(ACTOR, "admin", True), ("u-3", "user", True)], ["u-3"]]


@pytest.mark.parametrize("tenant", [None, ""])
def test_no_tenant_runs_no_sql(store_with: MakeStore, tenant: str | None) -> None:
    store, sessions = store_with()

    with tenant_context(tenant), pytest.raises(PrincipalRequiredError):
        store.reset_password("u-2", NEW_HASH, actor_id=ACTOR)

    assert sessions == []


def test_target_not_found(store_with: MakeStore) -> None:
    store, sessions = store_with(results=[[]])

    with pytest.raises(UserNotFoundError):
        _reset(store, "u-foreign")

    assert len(sessions[0].statements) == 1
    assert sessions[0].rolled_back
    assert not sessions[0].committed


def test_own_row_refused(store_with: MakeStore) -> None:
    store, sessions = store_with(results=[["admin"]])

    with pytest.raises(SelfPasswordResetError):
        _reset(store, ACTOR)

    assert len(sessions[0].statements) == 1
    assert sessions[0].rolled_back


def test_actor_refused_by_lock(store_with: MakeStore) -> None:
    store, sessions = store_with(results=[["user"], [("u-3", "user", True)]])

    with pytest.raises(PrincipalRequiredError):
        _reset(store, "u-3")

    assert len(sessions[0].statements) == 2
    assert all(not _sql(s).startswith("UPDATE") for s in sessions[0].statements)
    assert sessions[0].rolled_back
    assert not sessions[0].committed


def test_lock_is_one_for_update_ordered_by_id(store_with: MakeStore) -> None:
    store, sessions = store_with(results=_changed_results())

    assert _reset(store, "u-3") is True

    locks = [s for s in sessions[0].statements if "FOR UPDATE" in _sql(s)]
    assert len(locks) == 1
    sql = _sql(locks[0])
    assert "ORDER BY users.id" in sql
    assert "FOR SHARE" not in sql
    params = _params(locks[0])
    assert params["tenant_id_1"] == TENANT
    assert sorted(params["id_1"]) == sorted([ACTOR, "u-3"])


def test_update_has_distinct_condition_and_no_is_active(store_with: MakeStore) -> None:
    store, sessions = store_with(results=_changed_results())

    _reset(store, "u-3")

    upd = sessions[0].statements[2]
    sql = _sql(upd)
    assert sql.startswith("UPDATE users SET password_hash=")
    assert "users.password_hash != " in sql
    assert "is_active" not in sql
    assert "RETURNING users.id" in sql
    params = _params(upd)
    assert params["id_1"] == "u-3"
    assert params["tenant_id_1"] == TENANT
    assert params["password_hash"] == NEW_HASH
    assert sessions[0].committed


def test_changed_row_appends_one_audit_row_without_secret(store_with: MakeStore) -> None:
    store, sessions = store_with(results=_changed_results())

    assert _reset(store, "u-3") is True

    audit = sessions[0].statements[-1]
    assert _sql(audit).startswith("INSERT INTO admin_action_audit")
    params = _params(audit)
    assert params["action"] == "reset_password"
    assert params["actor_id"] == ACTOR
    assert params["target_id"] == "u-3"
    assert NEW_HASH not in params.values()


def test_false_update_writes_no_audit(store_with: MakeStore) -> None:
    store, sessions = store_with(
        results=[["user"], [(ACTOR, "admin", True), ("u-3", "user", True)], []]
    )

    assert _reset(store, "u-3") is False

    assert len(sessions[0].statements) == 3
    assert all("admin_action_audit" not in _sql(s) for s in sessions[0].statements)
    assert sessions[0].committed


class _AuditFails(FakeSession):
    def execute(self, stmt: Any) -> Any:
        if _sql(stmt).startswith("INSERT INTO admin_action_audit"):
            raise OperationalError("INSERT", {}, Exception("audit down"))
        return super().execute(stmt)


def test_audit_failure_rolls_back(monkeypatch: pytest.MonkeyPatch) -> None:
    sessions: list[_AuditFails] = []

    def session(_engine: object) -> _AuditFails:
        sessions.append(_AuditFails(_changed_results(), None))
        return sessions[-1]

    store = PostgreSQLStore()
    monkeypatch.setattr(store, "_ensure_initialized", lambda: None)
    monkeypatch.setattr(user_store, "Session", session)

    with pytest.raises(OperationalError):
        _reset(store, "u-3")

    assert sessions[0].rolled_back
    assert not sessions[0].committed

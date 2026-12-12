"""``PostgreSQLStore.set_role`` with a scripted fake session.

Unit tests: check order, lock paths and transaction handling without a database.
The real queries and the trigger run in ``tests/integration/test_user_store_set_role.py``.
"""

from __future__ import annotations

import pytest
from sqlalchemy.exc import OperationalError

from core.security import PrincipalRequiredError, tenant_context
from core.users.errors import SelfRoleChangeError, UserNotFoundError
from plugins.relational_db.postgres import PostgreSQLStore
from unit.plugins.test_postgres_deactivate_port import ACTOR, TENANT, MakeStore, _params, _sql
from unit.plugins.test_postgres_deactivate_port import store_with as _store_with

store_with = _store_with


def _set_role(store: PostgreSQLStore, user_id: str, role: str, actor_id: str = ACTOR) -> bool:
    with tenant_context(TENANT):
        return store.set_role(user_id, role, actor_id=actor_id)


@pytest.mark.parametrize("tenant", [None, ""])
def test_no_tenant_raises_before_any_sql(store_with: MakeStore, tenant: str | None) -> None:
    store, sessions = store_with()

    with tenant_context(tenant), pytest.raises(PrincipalRequiredError):
        store.set_role("u-2", "admin", actor_id=ACTOR)

    assert sessions == []


def test_missing_target_raises_not_found(store_with: MakeStore) -> None:
    store, sessions = store_with(results=[[]])

    with pytest.raises(UserNotFoundError):
        _set_role(store, "u-x", "user")

    assert len(sessions[0].statements) == 1
    assert sessions[0].rolled_back


def test_self_change_is_refused_after_the_read(store_with: MakeStore) -> None:
    store, sessions = store_with(results=[["admin"]])

    with pytest.raises(SelfRoleChangeError):
        _set_role(store, ACTOR, "user")

    assert len(sessions[0].statements) == 1
    assert sessions[0].rolled_back


def test_admin_target_takes_the_ordered_admin_lock(store_with: MakeStore) -> None:
    store, sessions = store_with(results=[["admin"], ["a-0", ACTOR, "u-3"], ["u-3"], ["u-3"]])

    assert _set_role(store, "u-3", "user") is True

    _read, lock, upd, audit = sessions[0].statements
    assert "ORDER BY users.id" in _sql(lock)
    assert _sql(lock).rstrip().endswith("FOR UPDATE")
    sql = _sql(upd)
    assert sql.startswith("UPDATE users SET role=")
    assert "RETURNING users.id" in sql
    assert "session_version" not in sql
    assert _params(upd)["role"] == "user"
    assert _params(audit)["action"] == "demote_user"
    assert sessions[0].committed


def test_inactive_actor_is_refused_on_the_admin_path(store_with: MakeStore) -> None:
    store, sessions = store_with(results=[["admin"], ["u-3"]])

    with pytest.raises(PrincipalRequiredError):
        _set_role(store, "u-3", "user")

    assert len(sessions[0].statements) == 2
    assert sessions[0].rolled_back


def test_user_target_locks_actor_then_target_then_updates(store_with: MakeStore) -> None:
    store, sessions = store_with(results=[["user"], [ACTOR], ["u-3"], ["u-3"]])

    assert _set_role(store, "u-3", "admin") is True

    _read, actor_lock, lock, upd, audit = sessions[0].statements
    assert _sql(actor_lock).rstrip().endswith("FOR SHARE")
    assert _params(actor_lock) == {"id_1": ACTOR, "tenant_id_1": TENANT, "role_1": "admin"}
    assert _params(lock) == {"id_1": "u-3", "tenant_id_1": TENANT}
    assert "users.is_active" in _sql(upd)
    assert "users.role !=" in _sql(upd)
    assert _params(audit) == {
        "tenant_id": TENANT,
        "actor_id": ACTOR,
        "action": "promote_user",
        "target_id": "u-3",
    }


def test_inactive_actor_is_refused_before_the_target_lock(store_with: MakeStore) -> None:
    store, sessions = store_with(results=[["user"], []])

    with pytest.raises(PrincipalRequiredError):
        _set_role(store, "u-3", "admin")

    assert len(sessions[0].statements) == 2
    assert not sessions[0].committed


def test_no_row_changed_is_a_noop_without_audit(store_with: MakeStore) -> None:
    store, sessions = store_with(results=[["user"], [ACTOR], ["u-3"], []])

    assert _set_role(store, "u-3", "user") is False

    assert len(sessions[0].statements) == 4
    assert sessions[0].committed


def test_db_error_propagates_and_rolls_back(store_with: MakeStore) -> None:
    error = OperationalError("SELECT", {}, Exception("down"))
    store, sessions = store_with(error=error)

    with pytest.raises(OperationalError) as caught:
        _set_role(store, "u-2", "user")

    assert caught.value is error
    assert sessions[0].rolled_back

"""``PostgreSQLStore.activate_user`` with a scripted fake session.

Unit tests: check order, lock shape and transaction handling without a database.
The real queries and the trigger run in ``tests/integration/test_user_store_activate.py``.
"""

from __future__ import annotations

import pytest
from sqlalchemy.exc import OperationalError

from core.security import PrincipalRequiredError, tenant_context
from core.users.errors import UserNotFoundError
from plugins.relational_db.postgres import PostgreSQLStore
from unit.plugins.test_postgres_deactivate_port import ACTOR, TENANT, MakeStore, _params, _sql
from unit.plugins.test_postgres_deactivate_port import store_with as _store_with

# Reuse the scripted-session fixture of the deactivate port tests under the same name.
store_with = _store_with


def _activate(store: PostgreSQLStore, user_id: str, actor_id: str = ACTOR) -> bool:
    with tenant_context(TENANT):
        return store.activate_user(user_id, actor_id=actor_id)


@pytest.mark.parametrize("tenant", [None, ""])
def test_no_tenant_raises_before_any_sql(store_with: MakeStore, tenant: str | None) -> None:
    store, sessions = store_with()

    with tenant_context(tenant), pytest.raises(PrincipalRequiredError):
        store.activate_user("u-2", actor_id=ACTOR)

    assert sessions == []


def test_missing_or_foreign_target_raises_not_found(store_with: MakeStore) -> None:
    """Scenario: Foreign or missing id."""
    store, sessions = store_with(results=[[]])

    with pytest.raises(UserNotFoundError):
        _activate(store, "u-foreign")

    assert len(sessions[0].statements) == 1
    assert _params(sessions[0].statements[0]) == {"id_1": "u-foreign", "tenant_id_1": TENANT}
    assert sessions[0].rolled_back
    assert not sessions[0].committed


def test_inactive_actor_is_refused_before_the_update(store_with: MakeStore) -> None:
    """Scenario: Non-admin caller at the store level."""
    store, sessions = store_with(results=[["user"], [("u-3", "user", False)]])

    with pytest.raises(PrincipalRequiredError):
        _activate(store, "u-3")

    assert len(sessions[0].statements) == 2
    assert sessions[0].rolled_back
    assert not sessions[0].committed


def test_locks_actor_and_target_in_one_ordered_statement(store_with: MakeStore) -> None:
    """Scenario: Store activates an inactive user."""
    store, sessions = store_with(
        results=[["user"], [(ACTOR, "admin", True), ("u-3", "user", False)], ["u-3"]]
    )

    assert _activate(store, "u-3") is True

    _read, lock, upd, _audit = sessions[0].statements
    sql_lock = _sql(lock)
    assert "ORDER BY users.id" in sql_lock
    assert sql_lock.rstrip().endswith("FOR UPDATE")
    assert "FOR SHARE" not in sql_lock
    params = _params(lock)
    assert params["tenant_id_1"] == TENANT
    assert sorted(params["id_1"]) == sorted([ACTOR, "u-3"])
    sql = _sql(upd)
    assert sql.startswith("UPDATE users SET is_active=")
    assert "session_version" not in sql
    assert "RETURNING users.id" in sql
    params = _params(upd)
    assert params["id_1"] == "u-3"
    assert params["tenant_id_1"] == TENANT
    assert params["is_active"] is True
    assert sessions[0].committed


def test_self_activation_uses_the_single_row_as_actor_and_target(store_with: MakeStore) -> None:
    store, sessions = store_with(results=[["admin"], [(ACTOR, "admin", True)], []])

    assert _activate(store, ACTOR) is False

    assert sessions[0].committed


def test_changed_row_appends_one_audit_row(store_with: MakeStore) -> None:
    store, sessions = store_with(
        results=[["user"], [(ACTOR, "admin", True), ("u-3", "user", False)], ["u-3"]]
    )

    assert _activate(store, "u-3") is True

    audit = sessions[0].statements[-1]
    assert _sql(audit).startswith("INSERT INTO admin_action_audit")
    assert _params(audit) == {
        "tenant_id": TENANT,
        "actor_id": ACTOR,
        "action": "activate_user",
        "target_id": "u-3",
    }


def test_already_active_is_a_noop_without_audit(store_with: MakeStore) -> None:
    """Scenario: Already active user is a no-op."""
    store, sessions = store_with(
        results=[["user"], [(ACTOR, "admin", True), ("u-3", "user", False)], []]
    )

    assert _activate(store, "u-3") is False

    assert len(sessions[0].statements) == 3
    assert all("admin_action_audit" not in _sql(s) for s in sessions[0].statements)
    assert sessions[0].committed


def test_db_error_propagates_and_rolls_back(store_with: MakeStore) -> None:
    error = OperationalError("SELECT", {}, Exception("down"))
    store, sessions = store_with(error=error)

    with pytest.raises(OperationalError) as caught:
        _activate(store, "u-2")

    assert caught.value is error
    assert sessions[0].rolled_back

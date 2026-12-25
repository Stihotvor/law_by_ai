"""``erase_user_data`` and ``erase_own_data`` of the store with a scripted fake session.

Unit tests: check order, lock shape and transaction handling without a database. The real
rows are checked in ``tests/integration/test_erase_user_data.py``.
"""

from __future__ import annotations

from typing import Any

import pytest

from core.security import PrincipalRequiredError, tenant_context
from core.users.errors import UserNotFoundError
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

EMAIL = "u-3@x.pl"
LOCKED = [(ACTOR, "admin", True), ("u-3", "user", True)]


class _KwSession(FakeSession):
    """Accepts the execution options of the bulk deletes."""

    def execute(self, stmt: Any, **_: Any) -> Any:
        return super().execute(stmt)


@pytest.fixture(autouse=True)
def _session_with_options(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("unit.plugins.test_postgres_deactivate_port.FakeSession", _KwSession)


def _erase(store: PostgreSQLStore, user_id: str = "u-3", actor_id: str = ACTOR) -> bool:
    with tenant_context(TENANT):
        return store.erase_user_data(user_id, actor_id=actor_id)


def _erase_own(store: PostgreSQLStore) -> bool:
    with tenant_context(TENANT):
        return store.erase_own_data(email=EMAIL)


@pytest.mark.parametrize("tenant", [None, ""])
def test_no_tenant_runs_no_sql(store_with: MakeStore, tenant: str | None) -> None:
    store, sessions = store_with()
    with tenant_context(tenant):
        with pytest.raises(PrincipalRequiredError):
            store.erase_user_data("u-3", actor_id=ACTOR)
        with pytest.raises(PrincipalRequiredError):
            store.erase_own_data(email=EMAIL)
    assert sessions == []


def test_missing_or_foreign_target_deletes_nothing(store_with: MakeStore) -> None:
    store, sessions = store_with(results=[[]])
    with pytest.raises(UserNotFoundError):
        _erase(store)
    assert len(sessions[0].statements) == 1
    assert sessions[0].rolled_back


@pytest.mark.parametrize(
    "locked", [[("u-3", "user", True)], [(ACTOR, "user", True)], [(ACTOR, "admin", False)]]
)
def test_actor_must_be_an_active_admin(store_with: MakeStore, locked: list[Any]) -> None:
    store, sessions = store_with(results=[["user"], locked])
    with pytest.raises(PrincipalRequiredError):
        _erase(store)
    assert not any(_sql(s).startswith("DELETE") for s in sessions[0].statements)
    assert sessions[0].rolled_back


@pytest.mark.parametrize(("answers", "ticks"), [(["a1", "a2"], ["k"]), (["a1"], []), ([], ["k"])])
def test_admin_erasure_deletes_both_tables_and_audits_once(
    store_with: MakeStore, answers: list[str], ticks: list[str]
) -> None:
    store, sessions = store_with(results=[["user"], LOCKED, answers, ticks])
    assert _erase(store) is True
    _, lock, answer, progress, audit = sessions[0].statements
    assert "FOR UPDATE" in _sql(lock)
    for stmt, table in ((answer, "answer"), (progress, "procedure_progress")):
        assert _sql(stmt).split()[:4] == ["DELETE", "FROM", table, "WHERE"]
        assert _params(stmt) == {"tenant_id_1": TENANT, "user_id_1": "u-3"}
    assert _sql(audit).startswith("INSERT INTO admin_action_audit")
    assert _params(audit) == {
        "tenant_id": TENANT,
        "actor_id": ACTOR,
        "action": "erase_user_data",
        "target_id": "u-3",
    }
    assert sessions[0].committed


def test_nothing_stored_writes_no_audit(store_with: MakeStore) -> None:
    store, sessions = store_with(results=[["user"], LOCKED, [], []])
    assert _erase(store) is False
    assert len(sessions[0].statements) == 4
    assert sessions[0].committed


def test_own_erasure_locks_the_active_user_and_names_them_as_actor(store_with: MakeStore) -> None:
    store, sessions = store_with(results=[["u-3"], ["a1"], []])
    assert _erase_own(store) is True
    lock, answer, _, audit = sessions[0].statements
    sql = _sql(lock)
    assert "FOR UPDATE" in sql
    assert "users.is_active" in sql
    assert _params(lock) == {"tenant_id_1": TENANT, "email_1": EMAIL}
    assert _params(answer)["user_id_1"] == "u-3"
    assert (_params(audit)["actor_id"], _params(audit)["target_id"]) == ("u-3", "u-3")


def test_own_erasure_of_an_unknown_or_inactive_user_is_refused(store_with: MakeStore) -> None:
    store, sessions = store_with(results=[[]])
    with pytest.raises(PrincipalRequiredError):
        _erase_own(store)
    assert len(sessions[0].statements) == 1
    assert sessions[0].rolled_back

"""Two admin actions on one user at the same time, against a live PostgreSQL.

Marked ``integration``: the store runs as ``lawbyai_app``. Two threads start behind a
barrier and use their own connections. Ids are chosen so that the target sorts before
and after the acting admin: a lock order that is not by id deadlocks in one of the two.
Skipped if PostgreSQL is unreachable.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable, Iterator
from threading import Barrier, Thread
from typing import Any

import pytest
from users_helpers import HASH, OwnerSql, app_store, unique_email

from core.security import PrincipalRequiredError, tenant_context
from plugins.relational_db.postgres import PostgreSQLStore

pytestmark = pytest.mark.integration

TENANT = "user-races"
RUNS = 20
MAX_CALL_S = 5.0  # done-when limit of one call in the 20-run races
JOIN_S = 30.0
HASH_1 = "$2b$12$oneoneoneoneoneoneoneeOabcdefghijklmnopqrstuvwxyz01234"
HASH_2 = "$2b$12$twotwotwotwotwotwotwooOabcdefghijklmnopqrstuvwxyz01234"
Call = Callable[[], object]


@pytest.fixture
def store(postgres_url: str, owner_sql: OwnerSql) -> Iterator[PostgreSQLStore]:
    with app_store(owner_sql, (TENANT,)) as s:
        yield s


def _insert_with_id(owner_sql: OwnerSql, user_id: str, role: str) -> str:
    """Insert an active user with a chosen id, so the test controls the lock order."""
    owner_sql(
        TENANT,
        "INSERT INTO users (id, tenant_id, email, password_hash, role, name, is_active) "
        "VALUES (:i, :t, :e, :h, :r, 'N', true)",
        i=user_id,
        t=TENANT,
        e=unique_email("race"),
        h=HASH,
        r=role,
    )
    return user_id


def _pair(owner_sql: OwnerSql, *, target_first: bool) -> tuple[str, str]:
    """Return ``(actor, target)``; the target id sorts before the actor when asked."""
    low, high = f"0-{uuid.uuid4().hex}", f"z-{uuid.uuid4().hex}"
    target, actor = (low, high) if target_first else (high, low)
    return _insert_with_id(owner_sql, actor, "admin"), _insert_with_id(owner_sql, target, "user")


def _run_both(first: Call, second: Call) -> tuple[list[object], list[float]]:
    """Run both calls at once; return their results (or errors) and their durations."""
    barrier = Barrier(2)
    results: list[object] = [None, None]
    seconds = [0.0, 0.0]

    def work(slot: int, call: Call) -> None:
        with tenant_context(TENANT):  # a new thread has no tenant
            barrier.wait()
            start = time.monotonic()
            try:
                results[slot] = call()
            except Exception as exc:
                results[slot] = exc
            seconds[slot] = time.monotonic() - start

    threads = [Thread(target=work, args=(i, c), daemon=True) for i, c in enumerate((first, second))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=JOIN_S)
    assert not any(thread.is_alive() for thread in threads)
    return results, seconds


def _state(owner_sql: OwnerSql, user_id: str) -> tuple[Any, ...]:
    sql = "SELECT password_hash, is_active, session_version FROM users WHERE id = :i"
    return tuple(owner_sql(TENANT, sql, i=user_id)[0])


def _audits(owner_sql: OwnerSql, target: str) -> list[str]:
    sql = "SELECT action FROM admin_action_audit WHERE target_id = :i ORDER BY action"
    return [str(r[0]) for r in owner_sql(TENANT, sql, i=target)]


@pytest.mark.parametrize("target_first", [True, False])
def test_two_resets_at_once_both_apply(
    store: PostgreSQLStore, owner_sql: OwnerSql, target_first: bool
) -> None:
    """Both resets succeed one after the other; the stored hash is one of the two."""
    for _ in range(RUNS):
        actor, target = _pair(owner_sql, target_first=target_first)
        before = _state(owner_sql, target)

        results, seconds = _run_both(
            lambda a=actor, t=target: store.reset_password(t, HASH_1, actor_id=a),
            lambda a=actor, t=target: store.reset_password(t, HASH_2, actor_id=a),
        )

        assert results == [True, True]
        assert max(seconds) < MAX_CALL_S
        password_hash, active, version = _state(owner_sql, target)
        assert password_hash in (HASH_1, HASH_2)
        assert (active, version) == (True, before[2] + 2)
        assert _audits(owner_sql, target) == ["reset_password", "reset_password"]


@pytest.mark.parametrize("target_first", [True, False])
def test_reset_against_deactivate_applies_both(
    store: PostgreSQLStore, owner_sql: OwnerSql, target_first: bool
) -> None:
    """No deadlock and no lost change: the user is inactive with the new password."""
    for _ in range(RUNS):
        actor, target = _pair(owner_sql, target_first=target_first)
        before = _state(owner_sql, target)

        results, seconds = _run_both(
            lambda a=actor, t=target: store.reset_password(t, HASH_1, actor_id=a),
            lambda a=actor, t=target: store.deactivate_user(t, actor_id=a),
        )

        assert results == [True, True]
        assert max(seconds) < MAX_CALL_S
        assert _state(owner_sql, target) == (HASH_1, False, before[2] + 2)
        assert _audits(owner_sql, target) == ["deactivate_user", "reset_password"]


def test_two_admins_demote_each_other_one_wins(store: PostgreSQLStore, owner_sql: OwnerSql) -> None:
    """One success and one refusal in every run; the tenant keeps one active admin."""
    for _ in range(RUNS):
        owner_sql(TENANT, "DELETE FROM users WHERE tenant_id = :t", t=TENANT)
        ada = _insert_with_id(owner_sql, f"0-{uuid.uuid4().hex}", "admin")
        cy = _insert_with_id(owner_sql, f"z-{uuid.uuid4().hex}", "admin")

        results, seconds = _run_both(
            lambda a=ada, c=cy: store.set_role(c, "user", actor_id=a),
            lambda a=ada, c=cy: store.set_role(a, "user", actor_id=c),
        )

        assert sorted(type(r).__name__ for r in results) == [
            PrincipalRequiredError.__name__,
            "bool",
        ]
        assert True in results
        assert max(seconds) < MAX_CALL_S
        winner, loser = (ada, cy) if results[0] is True else (cy, ada)
        roles = owner_sql(TENANT, "SELECT id, role FROM users WHERE tenant_id = :t", t=TENANT)
        assert {str(r[0]): str(r[1]) for r in roles} == {winner: "admin", loser: "user"}
        assert _audits(owner_sql, loser) == ["demote_user"]
        assert _audits(owner_sql, winner) == []


@pytest.mark.parametrize("target_first", [True, False])
@pytest.mark.parametrize(("old_role", "new_role"), [("user", "admin"), ("admin", "user")])
def test_role_change_against_deactivate(
    store: PostgreSQLStore, owner_sql: OwnerSql, old_role: str, new_role: str, target_first: bool
) -> None:
    """Two admins act on one user: no error, no call over the limit, the user ends inactive.

    Deactivate always applies. The role change applies only when it comes first.
    """
    for _ in range(RUNS):
        low, high = f"0-{uuid.uuid4().hex}", f"z-{uuid.uuid4().hex}"
        target = _insert_with_id(owner_sql, low if target_first else high, old_role)
        first = _insert_with_id(owner_sql, f"m-{uuid.uuid4().hex}", "admin")
        second = _insert_with_id(owner_sql, f"n-{uuid.uuid4().hex}", "admin")

        results, seconds = _run_both(
            lambda a=first, t=target: store.set_role(t, new_role, actor_id=a),
            lambda a=second, t=target: store.deactivate_user(t, actor_id=a),
        )

        assert results in ([True, True], [False, True])
        assert max(seconds) < MAX_CALL_S
        (row,) = owner_sql(TENANT, "SELECT role, is_active FROM users WHERE id = :i", i=target)
        assert tuple(row) == (new_role if results[0] else old_role, False)
        action = "promote_user" if new_role == "admin" else "demote_user"
        assert _audits(owner_sql, target) == sorted(
            ["deactivate_user", *([action] if results[0] else [])]
        )

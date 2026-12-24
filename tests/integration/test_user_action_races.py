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

from core.security import tenant_context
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

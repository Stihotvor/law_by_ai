"""``PostgreSQLStore.set_role`` against a live PostgreSQL.

Marked ``integration``: runs as ``lawbyai_app``. Rows live in two test tenants
with unique emails; the owner ``lawbyai_owner`` deletes them afterwards. Skipped
if PostgreSQL is unreachable.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from users_helpers import OwnerSql, app_store, insert_id

from core.security import PrincipalRequiredError, tenant_context
from core.users.errors import SelfRoleChangeError, UserNotFoundError
from plugins.relational_db.postgres import PostgreSQLStore

pytestmark = pytest.mark.integration

TENANT_A = "store-role-a"
TENANT_B = "store-role-b"
_AUDIT_SQL = "SELECT action, count(*) FROM admin_action_audit WHERE tenant_id = :t GROUP BY action"


@pytest.fixture
def store(postgres_url: str, owner_sql: OwnerSql) -> Iterator[PostgreSQLStore]:
    with app_store(owner_sql, (TENANT_A, TENANT_B)) as s:
        yield s


def _state(owner_sql: OwnerSql, tenant: str, user_id: str) -> tuple[str, bool, int]:
    sql = "SELECT role, is_active, session_version FROM users WHERE id = :i"
    row = owner_sql(tenant, sql, i=user_id)[0]
    return str(row[0]), bool(row[1]), int(row[2])


def _audit(owner_sql: OwnerSql, tenant: str) -> dict[str, int]:
    return {str(a): int(n) for a, n in owner_sql(tenant, _AUDIT_SQL, t=tenant)}


def _set_role(
    store: PostgreSQLStore, tenant: str | None, user_id: str, role: str, actor_id: str
) -> bool:
    with tenant_context(tenant):
        return store.set_role(user_id, role, actor_id=actor_id)


def _deactivate(store: PostgreSQLStore, user_id: str, actor_id: str) -> None:
    with tenant_context(TENANT_A):
        assert store.deactivate_user(user_id, actor_id=actor_id) is True


def test_promote_and_demote(store: PostgreSQLStore, owner_sql: OwnerSql) -> None:
    """Scenario: Promote and demote."""
    actor = insert_id(store, TENANT_A, "admin")
    other = insert_id(store, TENANT_A, "admin")
    user = insert_id(store, TENANT_A, "user")
    user_before = _state(owner_sql, TENANT_A, user)
    other_before = _state(owner_sql, TENANT_A, other)
    audit = _audit(owner_sql, TENANT_A)

    assert _set_role(store, TENANT_A, user, "admin", actor) is True
    assert _set_role(store, TENANT_A, other, "user", actor) is True

    assert _state(owner_sql, TENANT_A, user) == ("admin", True, user_before[2] + 1)
    assert _state(owner_sql, TENANT_A, other) == ("user", True, other_before[2] + 1)
    after = _audit(owner_sql, TENANT_A)
    assert after.get("promote_user", 0) == audit.get("promote_user", 0) + 1
    assert after.get("demote_user", 0) == audit.get("demote_user", 0) + 1


def test_equal_role_is_noop(store: PostgreSQLStore, owner_sql: OwnerSql) -> None:
    """Scenario: No-op."""
    actor = insert_id(store, TENANT_A, "admin")
    user = insert_id(store, TENANT_A, "user")
    before = _state(owner_sql, TENANT_A, user)
    audit = _audit(owner_sql, TENANT_A)

    assert _set_role(store, TENANT_A, user, "user", actor) is False

    assert _state(owner_sql, TENANT_A, user) == before
    assert _audit(owner_sql, TENANT_A) == audit


def test_inactive_targets_are_unchanged(store: PostgreSQLStore, owner_sql: OwnerSql) -> None:
    """Scenario: Inactive targets."""
    actor = insert_id(store, TENANT_A, "admin")
    gone_admin = insert_id(store, TENANT_A, "admin")
    gone_user = insert_id(store, TENANT_A, "user")
    _deactivate(store, gone_admin, actor)
    _deactivate(store, gone_user, actor)
    before = [_state(owner_sql, TENANT_A, i) for i in (gone_admin, gone_user)]
    audit = _audit(owner_sql, TENANT_A)

    assert _set_role(store, TENANT_A, gone_admin, "user", actor) is False
    assert _set_role(store, TENANT_A, gone_user, "admin", actor) is False

    assert [_state(owner_sql, TENANT_A, i) for i in (gone_admin, gone_user)] == before
    assert _audit(owner_sql, TENANT_A) == audit


def test_self_and_foreign_ids(store: PostgreSQLStore, owner_sql: OwnerSql) -> None:
    """Scenario: Self and foreign ids."""
    actor = insert_id(store, TENANT_A, "admin")
    foreign = insert_id(store, TENANT_B, "user")
    before = _state(owner_sql, TENANT_B, foreign)

    with pytest.raises(SelfRoleChangeError):
        _set_role(store, TENANT_A, actor, "user", actor)
    with pytest.raises(UserNotFoundError):
        _set_role(store, TENANT_A, foreign, "admin", actor)

    assert _state(owner_sql, TENANT_B, foreign) == before


def test_caller_who_is_not_an_active_admin_changes_nothing(
    store: PostgreSQLStore, owner_sql: OwnerSql
) -> None:
    """Scenario: Store refuses a caller who is not an active admin."""
    admin = insert_id(store, TENANT_A, "admin")
    gone_admin = insert_id(store, TENANT_A, "admin")
    plain = insert_id(store, TENANT_A, "user")
    admin_target = insert_id(store, TENANT_A, "admin")
    user_target = insert_id(store, TENANT_A, "user")
    _deactivate(store, gone_admin, admin)
    ids = (admin_target, user_target, gone_admin, plain)
    before = [_state(owner_sql, TENANT_A, i) for i in ids]
    audit = _audit(owner_sql, TENANT_A)

    for actor in (gone_admin, plain):
        for target, role in ((admin_target, "user"), (user_target, "admin")):
            with pytest.raises(PrincipalRequiredError):
                _set_role(store, TENANT_A, target, role, actor)

    assert [_state(owner_sql, TENANT_A, i) for i in ids] == before
    assert _audit(owner_sql, TENANT_A) == audit

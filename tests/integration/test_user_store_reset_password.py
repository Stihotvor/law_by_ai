"""``PostgreSQLStore.reset_password`` against a live PostgreSQL.

Marked ``integration``: runs as ``lawbyai_app``. Rows live in two test tenants
with unique emails; the owner ``lawbyai_owner`` deletes them afterwards. Skipped
if PostgreSQL is unreachable.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from users_helpers import HASH, OwnerSql, app_store, insert_id

from core.security import PrincipalRequiredError, tenant_context
from core.users.errors import SelfPasswordResetError, UserNotFoundError
from plugins.relational_db.postgres import PostgreSQLStore

pytestmark = pytest.mark.integration

TENANT_A = "store-rst-a"
TENANT_B = "store-rst-b"
MISSING_ID = "00000000-0000-4000-8000-000000000000"
NEW_HASH = "$2b$12$resetresetresetresetreOabcdefghijklmnopqrstuvwxyz01234"
OTHER_HASH = "$2b$12$otherotherotherotherotOabcdefghijklmnopqrstuvwxyz01234"
_AUDIT_SQL = (
    "SELECT count(*) FROM admin_action_audit WHERE tenant_id = :t AND action = 'reset_password'"
)


@pytest.fixture
def store(postgres_url: str, owner_sql: OwnerSql) -> Iterator[PostgreSQLStore]:
    """Real store as the app role; the owner deletes the rows of both test tenants."""
    with app_store(owner_sql, (TENANT_A, TENANT_B)) as s:
        yield s


def _state(owner_sql: OwnerSql, tenant: str, user_id: str) -> tuple[str, int, bool, str]:
    sql = "SELECT password_hash, session_version, is_active, role FROM users WHERE id = :i"
    row = owner_sql(tenant, sql, i=user_id)[0]
    return str(row[0]), int(row[1]), bool(row[2]), str(row[3])


def _audit_rows(owner_sql: OwnerSql, tenant: str) -> int:
    return int(owner_sql(tenant, _AUDIT_SQL, t=tenant)[0][0])


def _reset(
    store: PostgreSQLStore,
    tenant: str | None,
    user_id: str,
    actor_id: str,
    password_hash: str = NEW_HASH,
) -> bool:
    with tenant_context(tenant):
        return store.reset_password(user_id, password_hash, actor_id=actor_id)


def _audit_values(owner_sql: OwnerSql, tenant: str) -> list[Any]:
    sql = "SELECT * FROM admin_action_audit WHERE tenant_id = :t AND action = 'reset_password'"
    return [v for row in owner_sql(tenant, sql, t=tenant) for v in row]


def test_reset_active_user(store: PostgreSQLStore, owner_sql: OwnerSql) -> None:
    """Scenario: reset of another user changes the hash once."""
    admin = insert_id(store, TENANT_A, "admin")
    user = insert_id(store, TENANT_A, "user")
    _, version, _, _ = _state(owner_sql, TENANT_A, user)

    assert _reset(store, TENANT_A, user, admin) is True

    assert _state(owner_sql, TENANT_A, user)[:2] == (NEW_HASH, version + 1)
    assert _audit_rows(owner_sql, TENANT_A) == 1
    sql = "SELECT actor_id, target_id FROM admin_action_audit WHERE action = 'reset_password'"
    assert tuple(owner_sql(TENANT_A, sql)[0]) == (admin, user)


def test_reset_inactive_user_stays_inactive(store: PostgreSQLStore, owner_sql: OwnerSql) -> None:
    admin = insert_id(store, TENANT_A, "admin")
    user = insert_id(store, TENANT_A, "user")
    with tenant_context(TENANT_A):
        assert store.deactivate_user(user, actor_id=admin) is True

    assert _reset(store, TENANT_A, user, admin) is True

    assert _state(owner_sql, TENANT_A, user)[0] == NEW_HASH
    assert _state(owner_sql, TENANT_A, user)[2] is False
    assert _audit_rows(owner_sql, TENANT_A) == 1


def test_reset_other_admin_keeps_role(store: PostgreSQLStore, owner_sql: OwnerSql) -> None:
    admin = insert_id(store, TENANT_A, "admin")
    other = insert_id(store, TENANT_A, "admin")

    assert _reset(store, TENANT_A, other, admin) is True

    state = _state(owner_sql, TENANT_A, other)
    assert state[0] == NEW_HASH
    assert state[3] == "admin"
    sql = "SELECT actor_id FROM admin_action_audit WHERE action = 'reset_password'"
    assert owner_sql(TENANT_A, sql)[0][0] == admin


def test_same_hash_twice_returns_false(store: PostgreSQLStore, owner_sql: OwnerSql) -> None:
    """Scenario: same hash is not a change."""
    admin = insert_id(store, TENANT_A, "admin")
    user = insert_id(store, TENANT_A, "user")
    assert _reset(store, TENANT_A, user, admin) is True
    before = _state(owner_sql, TENANT_A, user)

    assert _reset(store, TENANT_A, user, admin) is False

    assert _state(owner_sql, TENANT_A, user) == before
    assert _audit_rows(owner_sql, TENANT_A) == 1


def test_no_tenant(store: PostgreSQLStore, owner_sql: OwnerSql) -> None:
    admin = insert_id(store, TENANT_A, "admin")
    user = insert_id(store, TENANT_A, "user")
    before = _state(owner_sql, TENANT_A, user)

    for tenant in (None, ""):
        with pytest.raises(PrincipalRequiredError):
            _reset(store, tenant, user, admin)

    assert _state(owner_sql, TENANT_A, user) == before
    assert _audit_rows(owner_sql, TENANT_A) == 0


def test_missing_id(store: PostgreSQLStore, owner_sql: OwnerSql) -> None:
    admin = insert_id(store, TENANT_A, "admin")

    with pytest.raises(UserNotFoundError):
        _reset(store, TENANT_A, MISSING_ID, admin)

    assert _audit_rows(owner_sql, TENANT_A) == 0


def test_own_row_refused(store: PostgreSQLStore, owner_sql: OwnerSql) -> None:
    admin = insert_id(store, TENANT_A, "admin")
    before = _state(owner_sql, TENANT_A, admin)

    with pytest.raises(SelfPasswordResetError):
        _reset(store, TENANT_A, admin, admin)

    assert _state(owner_sql, TENANT_A, admin) == before
    assert _audit_rows(owner_sql, TENANT_A) == 0


def test_actor_not_admin(store: PostgreSQLStore, owner_sql: OwnerSql) -> None:
    admin = insert_id(store, TENANT_A, "admin")
    insert_id(store, TENANT_A, "admin")
    plain = insert_id(store, TENANT_A, "user")
    target = insert_id(store, TENANT_A, "user")
    gone = insert_id(store, TENANT_A, "admin")
    with tenant_context(TENANT_A):
        assert store.deactivate_user(gone, actor_id=admin) is True
    before = _state(owner_sql, TENANT_A, target)

    for actor in (plain, gone):
        with pytest.raises(PrincipalRequiredError):
            _reset(store, TENANT_A, target, actor)

    assert _state(owner_sql, TENANT_A, target) == before
    assert _audit_rows(owner_sql, TENANT_A) == 0


def test_tenant_leak(store: PostgreSQLStore, owner_sql: OwnerSql) -> None:
    admin_a = insert_id(store, TENANT_A, "admin")
    admin_b = insert_id(store, TENANT_B, "admin")
    user_b = insert_id(store, TENANT_B, "user")
    before_a = _state(owner_sql, TENANT_A, admin_a)
    before_b = _state(owner_sql, TENANT_B, user_b)

    with pytest.raises(UserNotFoundError):
        _reset(store, TENANT_A, user_b, admin_a)

    user_a = insert_id(store, TENANT_A, "user")
    before_user_a = _state(owner_sql, TENANT_A, user_a)
    with pytest.raises(UserNotFoundError):
        _reset(store, TENANT_B, user_a, admin_b)

    assert _state(owner_sql, TENANT_A, user_a) == before_user_a
    assert _state(owner_sql, TENANT_B, user_b) == before_b
    assert _state(owner_sql, TENANT_A, admin_a) == before_a
    assert _audit_rows(owner_sql, TENANT_A) == 0
    assert _audit_rows(owner_sql, TENANT_B) == 0


def test_audit_row_holds_no_secret(store: PostgreSQLStore, owner_sql: OwnerSql) -> None:
    admin = insert_id(store, TENANT_A, "admin")
    user = insert_id(store, TENANT_A, "user")

    assert _reset(store, TENANT_A, user, admin, OTHER_HASH) is True

    values = _audit_values(owner_sql, TENANT_A)
    assert values
    assert OTHER_HASH not in values
    assert HASH not in values
    assert not any(OTHER_HASH in str(value) for value in values)


def test_app_role_may_update_password_hash(store: PostgreSQLStore, owner_sql: OwnerSql) -> None:
    """The store runs as ``lawbyai_app``: a failure with SQLSTATE 42501 needs a grant migration."""
    admin = insert_id(store, TENANT_A, "admin")
    user = insert_id(store, TENANT_A, "user")

    assert _reset(store, TENANT_A, user, admin) is True

    assert _state(owner_sql, TENANT_A, user)[0] == NEW_HASH

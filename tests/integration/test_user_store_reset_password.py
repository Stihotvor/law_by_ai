"""``PostgreSQLStore.reset_password`` against a live PostgreSQL.

Marked ``integration``: runs as ``lawbyai_app``. Rows live in two test tenants
with unique emails; the owner ``lawbyai_owner`` deletes them afterwards. Skipped
if PostgreSQL is unreachable.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any
from unittest.mock import patch

import pytest
from fakes.users import FakeLimiter
from users_helpers import (
    HASH,
    SEED_PLAIN,
    OwnerSql,
    app_store,
    insert_id,
    seed_user,
    unique_email,
)

from core.security import (
    PrincipalRequiredError,
    RequestPrincipal,
    principal_context,
    tenant_context,
)
from core.users.errors import SelfPasswordResetError, UserNotFoundError
from core.users.service import UserService
from plugins.relational_db.postgres import PostgreSQLStore
from ui.components import auth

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


def _audit_values(owner_sql: OwnerSql, tenant: str, target_id: str) -> list[Any]:
    sql = (
        "SELECT * FROM admin_action_audit WHERE tenant_id = :t "
        "AND action = 'reset_password' AND target_id = :u"
    )
    return [v for row in owner_sql(tenant, sql, t=tenant, u=target_id) for v in row]


def test_reset_active_user(store: PostgreSQLStore, owner_sql: OwnerSql) -> None:
    """Scenario: reset of another user changes the hash once."""
    admin = insert_id(store, TENANT_A, "admin")
    user = insert_id(store, TENANT_A, "user")
    _, version, _, _ = _state(owner_sql, TENANT_A, user)
    rows = _audit_rows(owner_sql, TENANT_A)

    assert _reset(store, TENANT_A, user, admin) is True

    assert _state(owner_sql, TENANT_A, user)[:2] == (NEW_HASH, version + 1)
    assert _audit_rows(owner_sql, TENANT_A) == rows + 1
    sql = (
        "SELECT actor_id, target_id FROM admin_action_audit "
        "WHERE action = 'reset_password' AND actor_id = :a AND target_id = :u"
    )
    found = owner_sql(TENANT_A, sql, a=admin, u=user)
    assert [tuple(row) for row in found] == [(admin, user)]


def test_reset_inactive_user_stays_inactive(store: PostgreSQLStore, owner_sql: OwnerSql) -> None:
    admin = insert_id(store, TENANT_A, "admin")
    user = insert_id(store, TENANT_A, "user")
    with tenant_context(TENANT_A):
        assert store.deactivate_user(user, actor_id=admin) is True
    rows = _audit_rows(owner_sql, TENANT_A)

    assert _reset(store, TENANT_A, user, admin) is True

    assert _state(owner_sql, TENANT_A, user)[0] == NEW_HASH
    assert _state(owner_sql, TENANT_A, user)[2] is False
    assert _audit_rows(owner_sql, TENANT_A) == rows + 1


def test_reset_other_admin_keeps_role(store: PostgreSQLStore, owner_sql: OwnerSql) -> None:
    admin = insert_id(store, TENANT_A, "admin")
    other = insert_id(store, TENANT_A, "admin")
    rows = _audit_rows(owner_sql, TENANT_A)

    assert _reset(store, TENANT_A, other, admin) is True

    state = _state(owner_sql, TENANT_A, other)
    assert state[0] == NEW_HASH
    assert state[3] == "admin"
    assert _audit_rows(owner_sql, TENANT_A) == rows + 1
    sql = (
        "SELECT actor_id FROM admin_action_audit "
        "WHERE action = 'reset_password' AND actor_id = :a AND target_id = :u"
    )
    found = owner_sql(TENANT_A, sql, a=admin, u=other)
    assert [row[0] for row in found] == [admin]


def test_same_hash_twice_returns_false(store: PostgreSQLStore, owner_sql: OwnerSql) -> None:
    """Scenario: same hash is not a change."""
    admin = insert_id(store, TENANT_A, "admin")
    user = insert_id(store, TENANT_A, "user")
    assert _reset(store, TENANT_A, user, admin) is True
    before = _state(owner_sql, TENANT_A, user)
    rows = _audit_rows(owner_sql, TENANT_A)

    assert _reset(store, TENANT_A, user, admin) is False

    assert _state(owner_sql, TENANT_A, user) == before
    assert _audit_rows(owner_sql, TENANT_A) == rows


def test_no_tenant(store: PostgreSQLStore, owner_sql: OwnerSql) -> None:
    admin = insert_id(store, TENANT_A, "admin")
    user = insert_id(store, TENANT_A, "user")
    before = _state(owner_sql, TENANT_A, user)
    rows = _audit_rows(owner_sql, TENANT_A)

    for tenant in (None, ""):
        with pytest.raises(PrincipalRequiredError):
            _reset(store, tenant, user, admin)

    assert _state(owner_sql, TENANT_A, user) == before
    assert _audit_rows(owner_sql, TENANT_A) == rows


def test_missing_id(store: PostgreSQLStore, owner_sql: OwnerSql) -> None:
    admin = insert_id(store, TENANT_A, "admin")
    rows = _audit_rows(owner_sql, TENANT_A)

    with pytest.raises(UserNotFoundError):
        _reset(store, TENANT_A, MISSING_ID, admin)

    assert _audit_rows(owner_sql, TENANT_A) == rows


def test_own_row_refused(store: PostgreSQLStore, owner_sql: OwnerSql) -> None:
    admin = insert_id(store, TENANT_A, "admin")
    before = _state(owner_sql, TENANT_A, admin)
    rows = _audit_rows(owner_sql, TENANT_A)

    with pytest.raises(SelfPasswordResetError):
        _reset(store, TENANT_A, admin, admin)

    assert _state(owner_sql, TENANT_A, admin) == before
    assert _audit_rows(owner_sql, TENANT_A) == rows


def test_actor_not_admin(store: PostgreSQLStore, owner_sql: OwnerSql) -> None:
    admin = insert_id(store, TENANT_A, "admin")
    insert_id(store, TENANT_A, "admin")
    plain = insert_id(store, TENANT_A, "user")
    target = insert_id(store, TENANT_A, "user")
    gone = insert_id(store, TENANT_A, "admin")
    with tenant_context(TENANT_A):
        assert store.deactivate_user(gone, actor_id=admin) is True
    before = _state(owner_sql, TENANT_A, target)
    rows = _audit_rows(owner_sql, TENANT_A)

    for actor in (plain, gone):
        with pytest.raises(PrincipalRequiredError):
            _reset(store, TENANT_A, target, actor)

    assert _state(owner_sql, TENANT_A, target) == before
    assert _audit_rows(owner_sql, TENANT_A) == rows


def test_tenant_leak(store: PostgreSQLStore, owner_sql: OwnerSql) -> None:
    admin_a = insert_id(store, TENANT_A, "admin")
    admin_b = insert_id(store, TENANT_B, "admin")
    user_b = insert_id(store, TENANT_B, "user")
    before_a = _state(owner_sql, TENANT_A, admin_a)
    before_b = _state(owner_sql, TENANT_B, user_b)
    rows_a = _audit_rows(owner_sql, TENANT_A)
    rows_b = _audit_rows(owner_sql, TENANT_B)

    with pytest.raises(UserNotFoundError):
        _reset(store, TENANT_A, user_b, admin_a)

    user_a = insert_id(store, TENANT_A, "user")
    before_user_a = _state(owner_sql, TENANT_A, user_a)
    with pytest.raises(UserNotFoundError):
        _reset(store, TENANT_B, user_a, admin_b)

    assert _state(owner_sql, TENANT_A, user_a) == before_user_a
    assert _state(owner_sql, TENANT_B, user_b) == before_b
    assert _state(owner_sql, TENANT_A, admin_a) == before_a
    assert _audit_rows(owner_sql, TENANT_A) == rows_a
    assert _audit_rows(owner_sql, TENANT_B) == rows_b


def test_audit_row_holds_no_secret(store: PostgreSQLStore, owner_sql: OwnerSql) -> None:
    admin = insert_id(store, TENANT_A, "admin")
    user = insert_id(store, TENANT_A, "user")

    assert _reset(store, TENANT_A, user, admin, OTHER_HASH) is True

    values = _audit_values(owner_sql, TENANT_A, user)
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


class _OpenLimiter:
    def hit(self, actor_id: str) -> bool:
        return True


def _service(store: PostgreSQLStore) -> UserService:
    return UserService(store, _OpenLimiter(), _OpenLimiter(), FakeLimiter())


def test_inactive_user_logs_in_only_after_activation(
    store: PostgreSQLStore, owner_sql: OwnerSql, monkeypatch: pytest.MonkeyPatch
) -> None:
    """QA-010: reset keeps an inactive user out until an admin activates the row."""
    monkeypatch.setenv("BCRYPT_ROUNDS", "4")
    admin_email = unique_email("admin")
    seed_user(store, TENANT_A, admin_email, "admin")
    email = unique_email("user")
    user = seed_user(store, TENANT_A, email, "user")
    service = _service(store)
    new_password = "NewPass-5678"  # noqa: S105 (test value)
    principal = RequestPrincipal(email=admin_email, role="admin")

    with patch.object(auth, "_store", lambda: store):
        with tenant_context(TENANT_A), principal_context(principal):
            assert service.deactivate_user(user, admin_password=SEED_PLAIN) is True
            service.reset_password(user, new_password, admin_password=SEED_PLAIN)
        first = auth.authenticate(email, new_password)
        with tenant_context(TENANT_A), principal_context(principal):
            assert service.activate_user(user, admin_password=SEED_PLAIN) is True
        second = auth.authenticate(email, new_password)
        old = auth.authenticate(email, SEED_PLAIN)

    assert first is None
    assert second is not None
    assert second["email"] == email
    assert old is None


def test_same_password_again_still_changes_hash(
    store: PostgreSQLStore, owner_sql: OwnerSql, monkeypatch: pytest.MonkeyPatch
) -> None:
    """QA-039: bcrypt salts a new hash, so the same password is a change with an audit row."""
    monkeypatch.setenv("BCRYPT_ROUNDS", "4")
    admin_email = unique_email("admin")
    seed_user(store, TENANT_A, admin_email, "admin")
    user = insert_id(store, TENANT_A, "user")
    service = _service(store)
    password = "OldPass-1234"  # noqa: S105 (test value)
    principal = RequestPrincipal(email=admin_email, role="admin")
    with tenant_context(TENANT_A), principal_context(principal):
        service.reset_password(user, password, admin_password=SEED_PLAIN)
    hash_before, version_before, _, _ = _state(owner_sql, TENANT_A, user)
    rows_before = _audit_rows(owner_sql, TENANT_A)

    with tenant_context(TENANT_A), principal_context(principal):
        service.reset_password(user, password, admin_password=SEED_PLAIN)

    hash_after, version_after, _, _ = _state(owner_sql, TENANT_A, user)
    assert hash_after != hash_before
    assert version_after == version_before + 1
    assert _audit_rows(owner_sql, TENANT_A) == rows_before + 1

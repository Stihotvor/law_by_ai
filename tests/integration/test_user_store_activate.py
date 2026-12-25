"""``PostgreSQLStore.activate_user`` against a live PostgreSQL.

Marked ``integration``: runs as ``lawbyai_app``. Rows live in two test tenants
with unique emails; the owner ``lawbyai_owner`` deletes them afterwards. Skipped
if PostgreSQL is unreachable.
"""

from __future__ import annotations

from collections.abc import Iterator
from unittest.mock import patch

import pytest
from fakes.users import FakeLimiter
from users_helpers import SEED_PLAIN, OwnerSql, app_store, insert_id, seed_user, unique_email

from core.security import (
    PrincipalRequiredError,
    RequestPrincipal,
    principal_context,
    tenant_context,
)
from core.users.errors import UserNotFoundError
from core.users.service import UserService
from plugins.relational_db.postgres import PostgreSQLStore
from ui.components import auth

pytestmark = pytest.mark.integration

TENANT_A = "store-act-a"
TENANT_B = "store-act-b"
MISSING_ID = "00000000-0000-4000-8000-000000000000"
_AUDIT_SQL = (
    "SELECT count(*) FROM admin_action_audit WHERE tenant_id = :t AND action = 'activate_user'"
)


class _OpenLimiter:
    """Stand-in for the Redis create limiter: never refuses."""

    def hit(self, actor_id: str) -> bool:
        return True


@pytest.fixture
def store(postgres_url: str, owner_sql: OwnerSql) -> Iterator[PostgreSQLStore]:
    """Real store as the app role; the owner deletes the rows of both test tenants."""
    with app_store(owner_sql, (TENANT_A, TENANT_B)) as s:
        yield s


def _state(owner_sql: OwnerSql, tenant: str, user_id: str) -> tuple[bool, int]:
    sql = "SELECT is_active, session_version FROM users WHERE id = :i"
    rows = owner_sql(tenant, sql, i=user_id)
    return bool(rows[0][0]), int(rows[0][1])


def _audit_rows(owner_sql: OwnerSql, tenant: str) -> int:
    return int(owner_sql(tenant, _AUDIT_SQL, t=tenant)[0][0])


def _activate(store: PostgreSQLStore, tenant: str | None, user_id: str, actor_id: str) -> bool:
    with tenant_context(tenant):
        return store.activate_user(user_id, actor_id=actor_id)


def _inactive_user(store: PostgreSQLStore, tenant: str, admin: str) -> str:
    user = insert_id(store, tenant, "user")
    with tenant_context(tenant):
        assert store.deactivate_user(user, actor_id=admin) is True
    return user


def test_activates_inactive_user_with_audit_and_version_bump(
    store: PostgreSQLStore, owner_sql: OwnerSql
) -> None:
    """Scenario: Store activates an inactive user."""
    admin = insert_id(store, TENANT_A, "admin")
    user = _inactive_user(store, TENANT_A, admin)
    _, version = _state(owner_sql, TENANT_A, user)
    rows = _audit_rows(owner_sql, TENANT_A)

    assert _activate(store, TENANT_A, user, admin) is True

    assert _state(owner_sql, TENANT_A, user) == (True, version + 1)
    assert _audit_rows(owner_sql, TENANT_A) == rows + 1


def test_already_active_is_noop(store: PostgreSQLStore, owner_sql: OwnerSql) -> None:
    """Scenario: Already active user is a no-op."""
    admin = insert_id(store, TENANT_A, "admin")
    user = insert_id(store, TENANT_A, "user")
    before = _state(owner_sql, TENANT_A, user)
    rows = _audit_rows(owner_sql, TENANT_A)

    assert _activate(store, TENANT_A, user, admin) is False

    assert _state(owner_sql, TENANT_A, user) == before
    assert _audit_rows(owner_sql, TENANT_A) == rows


def test_foreign_or_missing_id_is_not_found(store: PostgreSQLStore, owner_sql: OwnerSql) -> None:
    """Scenario: Foreign or missing id."""
    admin = insert_id(store, TENANT_A, "admin")
    admin_b = insert_id(store, TENANT_B, "admin")
    foreign = _inactive_user(store, TENANT_B, admin_b)
    before = _state(owner_sql, TENANT_B, foreign)

    with pytest.raises(UserNotFoundError):
        _activate(store, TENANT_A, foreign, admin)
    with pytest.raises(UserNotFoundError):
        _activate(store, TENANT_A, MISSING_ID, admin)

    assert _state(owner_sql, TENANT_B, foreign) == before


def test_non_admin_actor_changes_nothing(store: PostgreSQLStore, owner_sql: OwnerSql) -> None:
    """Scenario: Non-admin caller at the store level."""
    admin = insert_id(store, TENANT_A, "admin")
    other_admin = insert_id(store, TENANT_A, "admin")
    plain = insert_id(store, TENANT_A, "user")
    target = _inactive_user(store, TENANT_A, admin)
    with tenant_context(TENANT_A):
        assert store.deactivate_user(other_admin, actor_id=admin) is True
    before = _state(owner_sql, TENANT_A, target)
    rows = _audit_rows(owner_sql, TENANT_A)

    for actor in (other_admin, plain):
        with pytest.raises(PrincipalRequiredError):
            _activate(store, TENANT_A, target, actor)

    assert _state(owner_sql, TENANT_A, target) == before
    assert _audit_rows(owner_sql, TENANT_A) == rows


def test_activated_user_logs_in_again(
    store: PostgreSQLStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Scenario: Activated user logs in again (real service, real store, real auth)."""
    monkeypatch.setenv("BCRYPT_ROUNDS", "4")
    admin_email = unique_email("admin")
    seed_user(store, TENANT_A, admin_email, "admin")
    email = unique_email("user")
    user = seed_user(store, TENANT_A, email, "user")
    service = UserService(store, _OpenLimiter(), FakeLimiter(), FakeLimiter())
    principal = RequestPrincipal(email=admin_email, role="admin")

    with patch.object(auth, "_store", lambda: store):
        with tenant_context(TENANT_A), principal_context(principal):
            assert service.deactivate_user(user, admin_password=SEED_PLAIN) is True
        assert auth.authenticate(email, SEED_PLAIN) is None
        with tenant_context(TENANT_A), principal_context(principal):
            assert service.activate_user(user, admin_password=SEED_PLAIN) is True
        result = auth.authenticate(email, SEED_PLAIN)

    assert result is not None
    assert result["email"] == email

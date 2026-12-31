"""Change of one's own password against a live PostgreSQL, as the app role."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fakes.users import FakeLimiter
from integration.users_helpers import (
    SEED_PLAIN,
    OwnerSql,
    app_store,
    seed_user,
    unique_email,
)

from core.security import (
    PrincipalRequiredError,
    RequestPrincipal,
    check_password,
    principal_context,
    tenant_context,
)
from core.users import StepUpFailedError, change_own_password
from plugins.relational_db.postgres import PostgreSQLStore

pytestmark = [pytest.mark.integration, pytest.mark.security]

TENANT, OTHER = "t-own-password", "t-own-password-other"
NEW = "brand-new-password-2"
AUDIT = (
    "SELECT actor_id, action FROM admin_action_audit WHERE target_id = :uid "
    "AND action = 'reset_password'"
)


@pytest.fixture
def store(postgres_url: str, owner_sql: OwnerSql) -> Iterator[PostgreSQLStore]:
    for tenant in (TENANT, OTHER):
        owner_sql(
            tenant,
            "INSERT INTO tenants (id, name) VALUES (:t, 'own password') ON CONFLICT DO NOTHING",
            t=tenant,
        )
    with app_store(owner_sql, (TENANT, OTHER)) as real:
        yield real


def _row(store: PostgreSQLStore, email: str) -> dict:
    row = store.get_login_user(email)
    assert row is not None
    return row


def _change(store: PostgreSQLStore, tenant: str, email: str, current: str) -> int:
    principal = RequestPrincipal(email=email, role="user")
    with tenant_context(tenant), principal_context(principal):
        return change_own_password(store, FakeLimiter(), current=current, new=NEW)


def test_new_hash_new_session_version_and_audit(
    store: PostgreSQLStore, owner_sql: OwnerSql
) -> None:
    email = unique_email()
    uid = seed_user(store, TENANT, email)
    before = _row(store, email)

    version = _change(store, TENANT, email, SEED_PLAIN)

    after = _row(store, email)
    assert version == after["session_version"] == before["session_version"] + 1
    assert check_password(NEW, after["password_hash"])
    assert [tuple(r) for r in owner_sql(TENANT, AUDIT, uid=uid)] == [(uid, "reset_password")]


def test_wrong_password_and_foreign_tenant_change_nothing(store: PostgreSQLStore) -> None:
    email = unique_email()
    seed_user(store, TENANT, email)
    before = _row(store, email)

    with pytest.raises(StepUpFailedError):
        _change(store, TENANT, email, "wrong-password-000")
    with pytest.raises(PrincipalRequiredError):
        _change(store, OTHER, email, SEED_PLAIN)
    with tenant_context(OTHER):
        assert store.own_credentials(email=email) is None
        assert (
            store.change_own_password(email=email, old_hash=before["password_hash"], new_hash="x")
            is None
        )

    assert _row(store, email) == before


def test_stale_hash_and_no_tenant(store: PostgreSQLStore) -> None:
    email = unique_email()
    seed_user(store, TENANT, email)
    before = _row(store, email)

    with tenant_context(TENANT):
        assert store.change_own_password(email=email, old_hash="stale", new_hash="x") is None
    with pytest.raises(PrincipalRequiredError):
        store.change_own_password(email=email, old_hash=before["password_hash"], new_hash="x")
    assert store.own_credentials(email=email) is None
    assert _row(store, email) == before


def test_inactive_user_cannot_change(store: PostgreSQLStore, owner_sql: OwnerSql) -> None:
    email = unique_email()
    uid = seed_user(store, TENANT, email)
    owner_sql(TENANT, "UPDATE users SET is_active = false WHERE id = :i", i=uid)
    before = _row(store, email)

    with tenant_context(TENANT):
        assert store.own_credentials(email=email) is None
        assert (
            store.change_own_password(email=email, old_hash=before["password_hash"], new_hash="x")
            is None
        )

    assert _row(store, email) == before

"""A role change by the real service and store applies at the next login.

Marked ``integration``: runs as ``lawbyai_app``. Skipped if PostgreSQL is unreachable.
"""

from __future__ import annotations

from collections.abc import Iterator
from unittest.mock import MagicMock, patch

import pytest
from fakes.users import FakeLimiter
from users_helpers import SEED_PLAIN, OwnerSql, app_store, seed_user, unique_email

from core.security import RequestPrincipal, principal_context, tenant_context
from core.users.service import UserService
from plugins.relational_db.postgres import PostgreSQLStore
from ui.components import auth

pytestmark = pytest.mark.integration

TENANT = "role-login-a"


class _OpenLimiter:
    def hit(self, actor_id: str) -> bool:
        return True


@pytest.fixture
def store(postgres_url: str, owner_sql: OwnerSql) -> Iterator[PostgreSQLStore]:
    with app_store(owner_sql, (TENANT,)) as s:
        yield s


def _version(store: PostgreSQLStore, email: str) -> int:
    row = store.get_login_user(email)
    assert row is not None
    return int(row["session_version"])


def test_promoted_user_gets_new_role_and_old_cookie_fails(
    store: PostgreSQLStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Scenario: Role change on login (real service, real store, real auth)."""
    monkeypatch.setenv("BCRYPT_ROUNDS", "4")
    admin_email = unique_email("admin")
    seed_user(store, TENANT, admin_email, "admin")
    email = unique_email("user")
    user = seed_user(store, TENANT, email, "user")
    service = UserService(store, _OpenLimiter(), FakeLimiter(), FakeLimiter())
    principal = RequestPrincipal(email=admin_email, role="admin")

    with patch.object(auth, "_store", lambda: store):
        before = auth.authenticate(email, SEED_PLAIN)
        version_before = _version(store, email)
        with tenant_context(TENANT), principal_context(principal):
            assert service.set_role(user, "admin", admin_password=SEED_PLAIN) is True
        after = auth.authenticate(email, SEED_PLAIN)
        version_after = _version(store, email)

    assert before is not None
    assert before["role"] == "user"
    assert after is not None
    assert after["role"] == "admin"
    # The old cookie claims the old version; the guard compares it with the row.
    assert version_after != version_before
    cookie = MagicMock()
    with patch.object(auth, "_store", lambda: store):
        with patch.object(auth, "_claim", lambda c: (email, version_before)):
            assert auth._session_user(cookie) is None
        with patch.object(auth, "_claim", lambda c: (email, version_after)):
            current = auth._session_user(cookie)
    assert current is not None
    assert current["role"] == "admin"

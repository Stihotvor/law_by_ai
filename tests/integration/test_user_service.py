"""``UserService`` on the real ``PostgreSQLStore`` and a live PostgreSQL (T6).

Marked ``integration``: the store runs as ``lawbyai_app``; the owner
``lawbyai_owner`` reads and deletes rows inside the two test tenants. Each
service call runs under ``tenant_context`` and ``principal_context``, as
``require_auth`` sets them after login. Login uses the real credential lookup
and ``session_version`` check of ``ui.components.auth``. Only the network edge
is faked: the browser cookie (``FakeCookie``), the Redis login throttle and,
outside the create-limit tests, the create limiter. The create-limit tests use
the real ``ActorThrottle`` on a live Redis. Skipped if PostgreSQL (or, for the
create-limit tests, Redis) is unreachable.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any, cast
from unittest.mock import patch

import jwt
import pytest
from factories.auth import COOKIE, KEY, FakeCookie
from fakes.users import FakeLimiter
from streamlit.testing.v1 import AppTest
from users_helpers import CreateKeys, OwnerSql, app_store, count_email, unique_email

from core.security import (
    PrincipalRequiredError,
    RequestPrincipal,
    principal_context,
    tenant_context,
)
from core.security.actor_throttle import ActorThrottle
from core.users.errors import (
    StepUpFailedError,
    StepUpThrottledError,
    UserCreateRefusedError,
    UserCreateThrottledError,
)
from core.users.service import UserService
from plugins.relational_db.postgres import PostgreSQLStore
from ui.components import auth

pytestmark = pytest.mark.integration

TENANT_A = "user-service-a"
TENANT_B = "user-service-b"
SEED_PLAIN = "seed-password-1"
NEW_PLAIN = "correct-horse-12"
MAX_SECONDS = 1.0
CREATE_MAX = 2
CREATE_WINDOW = 3600


class _OpenThrottle:
    """Stand-in for the Redis login throttle: never locked, records nothing."""

    def is_locked(self, email: str) -> bool:
        return False

    def record_failure(self, email: str) -> bool:
        return False

    def reset(self, email: str) -> None:
        return None


class _OpenLimiter:
    """Stand-in for the Redis create limiter: never refuses, records nothing."""

    def hit(self, actor_id: str) -> bool:
        return True


@pytest.fixture
def store(
    postgres_url: str, owner_sql: OwnerSql, monkeypatch: pytest.MonkeyPatch
) -> Iterator[PostgreSQLStore]:
    """Real store behind the auth adapter; the owner empties both test tenants."""
    monkeypatch.setenv("AUTH_COOKIE_KEY", KEY)
    monkeypatch.delenv("AUTH_COOKIE_NAME", raising=False)
    monkeypatch.delenv("AUTH_COOKIE_EXPIRY_DAYS", raising=False)
    monkeypatch.setenv("BCRYPT_ROUNDS", "4")
    FakeCookie.reset()
    with (
        app_store(owner_sql, (TENANT_A, TENANT_B)) as s,
        patch.object(auth, "_store", lambda: s),
        patch.object(auth, "CookieModel", FakeCookie),
        patch.object(auth, "_cookie_sent", lambda name: name in FakeCookie.jar),
        patch.object(auth, "_throttle", lambda: _OpenThrottle()),
    ):
        yield s


@pytest.fixture
def service(store: PostgreSQLStore) -> UserService:
    return UserService(store, _OpenLimiter(), FakeLimiter(), FakeLimiter())


@pytest.fixture
def limited(store: PostgreSQLStore, redis_client: CreateKeys) -> UserService:
    """Service with the real create limit (``CREATE_MAX`` per ``CREATE_WINDOW``) on Redis."""
    limiter = ActorThrottle(redis_client.client, CREATE_MAX, CREATE_WINDOW, "user:create:")
    return UserService(store, limiter, FakeLimiter(), FakeLimiter())


def _email(prefix: str) -> str:
    return unique_email(prefix, "example.com")


def _seed(store: PostgreSQLStore, tenant: str, role: str) -> tuple[str, str]:
    """Insert an active user with the seed path; return ``(id, email)``."""
    email = _email(role)
    with tenant_context(tenant):
        record = store.create_user(
            email=email, password=SEED_PLAIN, role=role, tenant_id=tenant, name="Seed"
        )
    return str(record["id"]), email


@contextmanager
def _as(email: str, role: str, tenant: str = TENANT_A) -> Iterator[None]:
    """Run the block as ``require_auth`` would after a login of *email*."""
    with tenant_context(tenant), principal_context(RequestPrincipal(email=email, role=role)):
        yield


def _rows(owner_sql: OwnerSql, tenant: str) -> list[tuple[Any, ...]]:
    sql = (
        "SELECT id, email, role, name, is_active, session_version, password_hash "
        "FROM users WHERE tenant_id = :t ORDER BY id"
    )
    return [tuple(r) for r in owner_sql(tenant, sql, t=tenant)]


# --- login through the real auth adapter ------------------------------------


def _script() -> None:
    import streamlit as st

    from ui.components.auth import require_auth

    user = require_auth()
    st.markdown(f"hello {user['role']} {user['tenant_id']}")


def _text(at: AppTest) -> str:
    return " ".join(str(m.value) for m in at.markdown)


def _login(email: str, password: str) -> AppTest:
    at = AppTest.from_function(_script).run()
    at.text_input(key="login_email").input(email)
    at.text_input(key="login_password").input(password)
    at.button[0].click()
    return at.run()


def _reload() -> AppTest:
    return AppTest.from_function(_script).run()


def _cookie_version() -> int:
    """Return the ``session_version`` the browser cookie claims (``email|version``)."""
    token = jwt.decode(FakeCookie.jar[COOKIE], options={"verify_signature": False})
    return int(str(token["username"]).rsplit("|", 1)[1])


# --- scenarios ----------------------------------------------------------------


def test_created_user_logs_in(store: PostgreSQLStore, service: UserService) -> None:
    """Scenario: Created user logs in (QA-001)."""
    _, admin_email = _seed(store, TENANT_A, "admin")
    email = _email("carol")

    with _as(admin_email, "admin"):
        record = service.create_user(
            email, NEW_PLAIN, "user", "Carol Nowak", admin_password=SEED_PLAIN
        )

    user = auth.authenticate(email, NEW_PLAIN)
    assert user is not None
    assert user["id"] == record["id"]
    assert user["tenant_id"] == TENANT_A
    assert record["tenant_id"] == TENANT_A
    assert auth.authenticate(email, "wrong-password-1") is None


def test_deactivated_user_is_refused(store: PostgreSQLStore, service: UserService) -> None:
    """Scenario: Deactivated user is refused (QA-002, QA-003)."""
    _, admin_email = _seed(store, TENANT_A, "admin")
    email = _email("bob")
    with _as(admin_email, "admin"):
        record = service.create_user(email, NEW_PLAIN, "user", "Bob", admin_password=SEED_PLAIN)
    logged_in = _login(email, NEW_PLAIN)
    assert f"hello user {TENANT_A}" in _text(logged_in)
    claimed = _cookie_version()

    with _as(admin_email, "admin"):
        assert service.deactivate_user(record["id"], admin_password=SEED_PLAIN) is True

    assert auth.authenticate(email, NEW_PLAIN) is None
    row = store.get_login_user(email)
    assert row is not None
    assert row["is_active"] is False
    assert row["session_version"] != claimed
    reloaded = _reload()
    assert "hello" not in _text(reloaded)
    assert FakeCookie.deleted == 1


def test_role_outside_valid_roles_is_refused(
    store: PostgreSQLStore, service: UserService, owner_sql: OwnerSql
) -> None:
    """Scenario: Privilege escalation (QA-019)."""
    _, admin_email = _seed(store, TENANT_A, "admin")
    email = _email("escalate")

    with _as(admin_email, "admin"), pytest.raises(UserCreateRefusedError):
        service.create_user(email, NEW_PLAIN, "superadmin", "Escalate", admin_password=SEED_PLAIN)

    for tenant in (TENANT_A, TENANT_B):
        assert count_email(owner_sql, tenant, email) == 0
    assert store.get_login_user(email) is None


def _attempts(service: UserService, admin_id: str, own_email: str) -> list[Callable[[], Any]]:
    return [
        lambda: service.create_user(
            _email("zed"), NEW_PLAIN, "user", "Zed", admin_password=SEED_PLAIN
        ),
        lambda: service.create_user(
            own_email, NEW_PLAIN, "admin", "Self Promote", admin_password=SEED_PLAIN
        ),
        lambda: service.create_user(
            _email("adm"), NEW_PLAIN, "admin", "New Admin", admin_password=SEED_PLAIN
        ),
        lambda: service.deactivate_user(admin_id, admin_password=SEED_PLAIN),
    ]


def test_role_user_changes_nothing(
    store: PostgreSQLStore, service: UserService, owner_sql: OwnerSql
) -> None:
    """Scenario: Role user (QA-030, QA-031, QA-048)."""
    admin_id, _ = _seed(store, TENANT_A, "admin")
    _seed(store, TENANT_A, "admin")
    _, user_email = _seed(store, TENANT_A, "user")
    before = _rows(owner_sql, TENANT_A)
    successes = 0

    with _as(user_email, "user"):
        for attempt in _attempts(service, admin_id, user_email):
            try:
                attempt()
                successes += 1
            except PrincipalRequiredError:
                pass

    assert successes == 0
    assert _rows(owner_sql, TENANT_A) == before


def test_duplicate_email_same_error_in_any_tenant(
    store: PostgreSQLStore, service: UserService, owner_sql: OwnerSql
) -> None:
    """Scenario: Duplicate email gives one generic error (QA-007, QA-008)."""
    _, admin_email = _seed(store, TENANT_A, "admin")
    _, own_email = _seed(store, TENANT_A, "user")
    _, foreign_email = _seed(store, TENANT_B, "user")
    before_a, before_b = _rows(owner_sql, TENANT_A), _rows(owner_sql, TENANT_B)

    with _as(admin_email, "admin"):
        with pytest.raises(UserCreateRefusedError) as own:
            service.create_user(own_email, NEW_PLAIN, "user", "Dup", admin_password=SEED_PLAIN)
        with pytest.raises(UserCreateRefusedError) as foreign:
            service.create_user(foreign_email, NEW_PLAIN, "user", "Dup", admin_password=SEED_PLAIN)

    assert str(own.value) == str(foreign.value)
    assert _rows(owner_sql, TENANT_A) == before_a
    assert _rows(owner_sql, TENANT_B) == before_b


def _timed[T](call: Callable[[], T]) -> tuple[T, float]:
    start = time.perf_counter()
    result = call()
    return result, time.perf_counter() - start


def test_each_action_under_one_second(
    store: PostgreSQLStore, service: UserService, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Scenario: Speed (QA-046), with the default bcrypt cost."""
    _, admin_email = _seed(store, TENANT_A, "admin")
    monkeypatch.delenv("BCRYPT_ROUNDS", raising=False)

    with _as(admin_email, "admin"):
        record, create_s = _timed(
            lambda: service.create_user(
                _email("fast"), NEW_PLAIN, "user", "Fast", admin_password=SEED_PLAIN
            )
        )
        listed, list_s = _timed(service.list_users)
        changed, deactivate_s = _timed(
            lambda: service.deactivate_user(record["id"], admin_password=SEED_PLAIN)
        )

    assert record["id"] in {r["id"] for r in listed.rows}
    assert changed is True
    assert create_s < MAX_SECONDS
    assert list_s < MAX_SECONDS
    assert deactivate_s < MAX_SECONDS


class _DeactivatesActorBeforeWrite:
    """Repo wrapper: the acting admin is deactivated right after the step-up check."""

    def __init__(self, store: PostgreSQLStore, owner_sql: OwnerSql) -> None:
        self._store, self._owner_sql = store, owner_sql

    def find_active_admin(self, email: str) -> Any:
        return self._store.find_active_admin(email)

    def admin_password_hash(self, user_id: str) -> str | None:
        found = self._store.admin_password_hash(user_id)
        assert found is not None
        self._owner_sql(TENANT_A, "UPDATE users SET is_active = false WHERE id = :i", i=user_id)
        return found

    def own_credentials(self, *, email: str) -> tuple[str, str] | None:
        return self._store.own_credentials(email=email)

    def change_own_password(self, *, email: str, old_hash: str, new_hash: str) -> int | None:
        return self._store.change_own_password(email=email, old_hash=old_hash, new_hash=new_hash)

    def insert_user(
        self, *, email: str, password_hash: str, role: str, name: str, actor_id: str
    ) -> Any:
        return self._store.insert_user(
            email=email, password_hash=password_hash, role=role, name=name, actor_id=actor_id
        )

    def list_users(self, *, search: str = "", offset: int = 0, limit: int = 20) -> Any:
        return self._store.list_users(search=search, offset=offset, limit=limit)

    def find_user(self, user_id: str) -> Any:
        return self._store.find_user(user_id)

    def deactivate_user(self, user_id: str, *, actor_id: str) -> bool:
        return self._store.deactivate_user(user_id, actor_id=actor_id)

    def activate_user(self, user_id: str, *, actor_id: str) -> bool:
        return self._store.activate_user(user_id, actor_id=actor_id)

    def set_role(self, user_id: str, role: str, *, actor_id: str) -> bool:
        return self._store.set_role(user_id, role, actor_id=actor_id)

    def reset_password(self, user_id: str, password_hash: str, *, actor_id: str) -> bool:
        return self._store.reset_password(user_id, password_hash, actor_id=actor_id)

    def erase_user_data(self, user_id: str, *, actor_id: str) -> bool:
        return self._store.erase_user_data(user_id, actor_id=actor_id)

    def erase_own_data(self, *, email: str) -> bool:
        return self._store.erase_own_data(email=email)


def test_actor_deactivated_between_check_and_write_is_refused(
    store: PostgreSQLStore, owner_sql: OwnerSql
) -> None:
    """The store re-checks the acting admin in the write transaction."""
    admin_id, admin_email = _seed(store, TENANT_A, "admin")
    user_id, _ = _seed(store, TENANT_A, "user")
    service = UserService(
        _DeactivatesActorBeforeWrite(store, owner_sql), _OpenLimiter(), FakeLimiter(), FakeLimiter()
    )
    email = _email("late")

    with _as(admin_email, "admin"), pytest.raises(PrincipalRequiredError):
        service.create_user(email, NEW_PLAIN, "user", "Late", admin_password=SEED_PLAIN)
    assert count_email(owner_sql, TENANT_A, email) == 0

    owner_sql(TENANT_A, "UPDATE users SET is_active = true WHERE id = :i", i=admin_id)
    with _as(admin_email, "admin"), pytest.raises(PrincipalRequiredError):
        service.deactivate_user(user_id, admin_password=SEED_PLAIN)
    rows = owner_sql(TENANT_A, "SELECT is_active FROM users WHERE id = :i", i=user_id)
    assert rows[0][0] is True


# --- create limit per acting admin (real ActorThrottle on a live Redis) --------


def _count(owner_sql: OwnerSql, tenant: str) -> int:
    rows = owner_sql(tenant, "SELECT count(*) FROM users WHERE tenant_id = :t", t=tenant)
    return int(rows[0][0])


def test_create_limit_refuses_third_attempt(
    store: PostgreSQLStore,
    limited: UserService,
    redis_client: CreateKeys,
    owner_sql: OwnerSql,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A refused duplicate counts; the third attempt is throttled and inserts nothing."""
    admin_id, admin_email = _seed(store, TENANT_A, "admin")
    _, taken = _seed(store, TENANT_A, "user")
    key = redis_client.track(admin_id)
    emails = (_email("first"), _email("third"))
    before = _count(owner_sql, TENANT_A)
    caplog.set_level(logging.INFO)

    with _as(admin_email, "admin"):
        limited.create_user(emails[0], NEW_PLAIN, "user", "First", admin_password=SEED_PLAIN)
        with pytest.raises(UserCreateRefusedError):
            limited.create_user(taken, NEW_PLAIN, "user", "Dup", admin_password=SEED_PLAIN)
        with pytest.raises(UserCreateThrottledError):
            limited.create_user(emails[1], NEW_PLAIN, "user", "Third", admin_password=SEED_PLAIN)

    assert _count(owner_sql, TENANT_A) == before + 1
    assert count_email(owner_sql, TENANT_A, emails[1]) == 0
    assert int(cast("bytes", redis_client.client.get(key))) == CREATE_MAX + 1
    assert 0 < cast("int", redis_client.client.ttl(key)) <= CREATE_WINDOW
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    throttled = [r for r in warnings if r.__dict__.get("error") == "UserCreateThrottledError"]
    assert [r.__dict__["actor_id"] for r in throttled] == [admin_id]
    dumped = [repr(r.__dict__) + r.getMessage() for r in caplog.records]
    assert not any(e in t for t in dumped for e in (*emails, taken))


def test_create_limit_is_per_admin(
    store: PostgreSQLStore, limited: UserService, redis_client: CreateKeys, owner_sql: OwnerSql
) -> None:
    """A throttled admin does not throttle a second admin of the tenant."""
    first_id, first_email = _seed(store, TENANT_A, "admin")
    second_id, second_email = _seed(store, TENANT_A, "admin")
    redis_client.track(first_id)
    redis_client.track(second_id)

    with _as(first_email, "admin"):
        for name in ("one", "two"):
            limited.create_user(_email(name), NEW_PLAIN, "user", name, admin_password=SEED_PLAIN)
        with pytest.raises(UserCreateThrottledError):
            limited.create_user(
                _email("three"), NEW_PLAIN, "user", "three", admin_password=SEED_PLAIN
            )
    email = _email("other")
    with _as(second_email, "admin"):
        limited.create_user(email, NEW_PLAIN, "user", "Other", admin_password=SEED_PLAIN)

    assert count_email(owner_sql, TENANT_A, email) == 1


# --- reset password ------------------------------------------------------------


def test_reset_throttle_real_redis(
    store: PostgreSQLStore, redis_client: CreateKeys, owner_sql: OwnerSql
) -> None:
    """The reset limiter counts under ``user:reset:`` and leaves ``user:create:`` alone."""
    admin_id, admin_email = _seed(store, TENANT_A, "admin")
    user_id, _ = _seed(store, TENANT_A, "user")
    create_key = redis_client.track(admin_id)
    reset_key = f"user:reset:{admin_id}"
    redis_client.client.delete(reset_key)
    reset = ActorThrottle(redis_client.client, CREATE_MAX, CREATE_WINDOW, "user:reset:")
    svc = UserService(store, _OpenLimiter(), reset, FakeLimiter())
    try:
        with _as(admin_email, "admin"):
            for _ in range(CREATE_MAX):
                svc.reset_password(user_id, NEW_PLAIN, admin_password=SEED_PLAIN)
            with pytest.raises(UserCreateThrottledError):
                svc.reset_password(user_id, NEW_PLAIN, admin_password=SEED_PLAIN)
        assert int(cast("bytes", redis_client.client.get(reset_key))) == CREATE_MAX + 1
        assert redis_client.client.get(create_key) is None
    finally:
        redis_client.client.delete(reset_key)


def test_reset_then_login(store: PostgreSQLStore, service: UserService) -> None:
    """After a reset the old password fails and the new one logs in."""
    _, admin_email = _seed(store, TENANT_A, "admin")
    user_id, email = _seed(store, TENANT_A, "user")

    with _as(admin_email, "admin"):
        service.reset_password(user_id, NEW_PLAIN, admin_password=SEED_PLAIN)

    assert "hello" not in _text(_login(email, SEED_PLAIN))
    assert f"hello user {TENANT_A}" in _text(_login(email, NEW_PLAIN))


def test_reset_ends_old_cookie(store: PostgreSQLStore, service: UserService) -> None:
    """A cookie minted before the reset no longer logs in."""
    _, admin_email = _seed(store, TENANT_A, "admin")
    user_id, email = _seed(store, TENANT_A, "user")
    assert f"hello user {TENANT_A}" in _text(_login(email, SEED_PLAIN))

    with _as(admin_email, "admin"):
        service.reset_password(user_id, NEW_PLAIN, admin_password=SEED_PLAIN)

    assert "hello" not in _text(_reload())


# --- step-up: the acting admin's own password (real hash and real Redis) --------


@pytest.fixture
def stepped(store: PostgreSQLStore, redis_client: CreateKeys) -> UserService:
    """Service with the real step-up limit (``CREATE_MAX`` wrong passwords) on Redis."""
    step_up = ActorThrottle(redis_client.client, CREATE_MAX, CREATE_WINDOW, "user:stepup:")
    return UserService(store, _OpenLimiter(), FakeLimiter(), step_up)


def test_wrong_own_password_changes_nothing(
    store: PostgreSQLStore, stepped: UserService, redis_client: CreateKeys, owner_sql: OwnerSql
) -> None:
    """Every action is refused, then the limit refuses the right password too."""
    admin_id, admin_email = _seed(store, TENANT_A, "admin")
    user_id, _ = _seed(store, TENANT_A, "user")
    key = f"user:stepup:{admin_id}"
    before = _rows(owner_sql, TENANT_A)
    wrong: dict[str, Any] = {"admin_password": "not-the-password"}
    calls: list[Callable[[], object]] = [
        lambda: stepped.create_user(_email("su"), NEW_PLAIN, "user", "S", **wrong),
        lambda: stepped.deactivate_user(user_id, **wrong),
        lambda: stepped.activate_user(user_id, **wrong),
        lambda: stepped.set_role(user_id, "admin", **wrong),
        lambda: stepped.reset_password(user_id, NEW_PLAIN, **wrong),
    ]
    try:
        with _as(admin_email, "admin"):
            for call in calls:
                redis_client.client.delete(key)
                with pytest.raises(StepUpFailedError):
                    call()
            with pytest.raises(StepUpFailedError):
                calls[1]()
            with pytest.raises(StepUpThrottledError):
                stepped.deactivate_user(user_id, admin_password=SEED_PLAIN)
        assert _rows(owner_sql, TENANT_A) == before
        assert 0 < cast("int", redis_client.client.ttl(key)) <= CREATE_WINDOW
    finally:
        redis_client.client.delete(key)


def test_right_own_password_clears_the_count(
    store: PostgreSQLStore, stepped: UserService, redis_client: CreateKeys
) -> None:
    admin_id, admin_email = _seed(store, TENANT_A, "admin")
    user_id, _ = _seed(store, TENANT_A, "user")
    key = f"user:stepup:{admin_id}"
    redis_client.client.delete(key)
    with _as(admin_email, "admin"):
        with pytest.raises(StepUpFailedError):
            stepped.deactivate_user(user_id, admin_password="not-the-password")  # noqa: S106
        assert stepped.deactivate_user(user_id, admin_password=SEED_PLAIN) is True
    assert redis_client.client.get(key) is None


def test_admin_password_hash_is_scoped(store: PostgreSQLStore, owner_sql: OwnerSql) -> None:
    """Only an active admin of the current tenant has a hash here."""
    admin_id, _ = _seed(store, TENANT_A, "admin")
    user_id, _ = _seed(store, TENANT_A, "user")
    foreign_id, _ = _seed(store, TENANT_B, "admin")
    gone_id, _ = _seed(store, TENANT_A, "admin")
    owner_sql(TENANT_A, "UPDATE users SET is_active = false WHERE id = :i", i=gone_id)

    with tenant_context(TENANT_A):
        assert (store.admin_password_hash(admin_id) or "").startswith("$2")
        for other in (user_id, foreign_id, gone_id):
            assert store.admin_password_hash(other) is None
    with tenant_context(None):
        assert store.admin_password_hash(admin_id) is None

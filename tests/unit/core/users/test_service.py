"""UserService rules, checked against a fake UserRepository."""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

import pytest
from fakes.users import ADMIN_PASSWORD, TENANT, FakeLimiter, FakeRepo
from redis.exceptions import RedisError

from core.security import (
    PrincipalRequiredError,
    RequestPrincipal,
    check_password,
    principal_context,
    tenant_context,
)
from core.security.passwords import MAX_PASSWORD_BYTES, MIN_PASSWORD_CHARS
from core.users import (
    PASSWORD_RULE,
    LastAdminError,
    SelfDeactivationError,
    SelfPasswordResetError,
    SelfRoleChangeError,
    UserCreateRefusedError,
    UserCreateThrottledError,
    UserNotFoundError,
    UserPage,
    UserRecord,
    UserService,
    create_input_problems,
)
from core.users.rules import role_action

GOOD_PASSWORD = "correct-horse-1"  # noqa: S105
SHORT_PASSWORD = "short-pw"  # noqa: S105


def _create(service: UserService, **overrides: str) -> UserRecord:
    args = {"email": "new@x.pl", "password": GOOD_PASSWORD, "role": "user", "name": "N"}
    args.update(overrides)
    return service.create_user(**args, admin_password=ADMIN_PASSWORD)


CALLS: dict[str, Callable[[UserService], object]] = {
    "create": _create,
    "deactivate": lambda s: s.deactivate_user("U2", admin_password=ADMIN_PASSWORD),
    "activate": lambda s: s.activate_user("U2", admin_password=ADMIN_PASSWORD),
    "set_role": lambda s: s.set_role("U2", "admin", admin_password=ADMIN_PASSWORD),
    "erase": lambda s: s.erase_user_data("U2", admin_password=ADMIN_PASSWORD),
    "list": lambda s: s.list_users(),
    "find": lambda s: s.find_user("U2"),
}


# Scenario: Role user is refused
@pytest.mark.parametrize("call", sorted(CALLS))
def test_role_user_is_refused(service: UserService, repo: FakeRepo, call: str) -> None:
    principal = RequestPrincipal("a@x.pl", "user")
    with (
        tenant_context(TENANT),
        principal_context(principal),
        pytest.raises(PrincipalRequiredError),
    ):
        CALLS[call](service)
    assert repo.writes == []


def test_no_principal_is_refused(service: UserService, repo: FakeRepo) -> None:
    with tenant_context(TENANT), pytest.raises(PrincipalRequiredError):
        service.list_users()
    assert repo.calls == []


# Scenario: Empty tenant
@pytest.mark.parametrize("tenant", [None, ""])
@pytest.mark.parametrize("call", sorted(CALLS))
def test_empty_tenant_refused_before_port(
    service: UserService, repo: FakeRepo, call: str, tenant: str | None
) -> None:
    principal = RequestPrincipal("a@x.pl", "admin")
    with (
        tenant_context(tenant),
        principal_context(principal),
        pytest.raises(PrincipalRequiredError),
    ):
        CALLS[call](service)
    assert repo.calls == []


# Scenario: Actor is not an active admin
@pytest.mark.parametrize("call", sorted(CALLS))
@pytest.mark.usefixtures("as_admin")
def test_actor_not_active_admin(call: str) -> None:
    repo = FakeRepo()
    repo.admin = None
    with pytest.raises(PrincipalRequiredError):
        CALLS[call](UserService(repo, FakeLimiter(), FakeLimiter(), FakeLimiter()))
    assert [name for name, _ in repo.calls] == ["find_active_admin"]


@pytest.mark.usefixtures("as_admin")
def test_actor_lookup_uses_normalised_principal_email(service: UserService, repo: FakeRepo) -> None:
    service.list_users()
    assert repo.calls[0] == ("find_active_admin", {"email": "a@x.pl"})


# Scenario: Invalid input
@pytest.mark.parametrize(
    "overrides",
    [
        {"role": "root"},
        {"role": ""},
        {"email": ""},
        {"email": "   "},
        {"email": "no-at.pl"},
        {"email": "a@@x.pl"},
        {"email": "a" * 252 + "@x.pl"},
        {"name": "n" * 257},
        {"password": "p" * 11},
        {"password": "ą" * 36 + "p"},
    ],
)
@pytest.mark.usefixtures("as_admin")
def test_invalid_input_refused(
    service: UserService, repo: FakeRepo, overrides: dict[str, str]
) -> None:
    with pytest.raises(UserCreateRefusedError):
        _create(service, **overrides)
    assert repo.writes == []


@pytest.mark.parametrize(
    "overrides",
    [
        {"email": "a" * 251 + "@x.pl"},
        {"name": "n" * 256},
        {"password": "p" * 12},
        {"password": "ą" * 36},
    ],
)
@pytest.mark.usefixtures("as_admin")
def test_limits_are_inclusive(
    service: UserService, repo: FakeRepo, overrides: dict[str, str]
) -> None:
    _create(service, **overrides)
    assert len(repo.writes) == 1


# QA-017: the password limit counts UTF-8 bytes, not characters
@pytest.mark.parametrize(
    "password",
    ["p" * MAX_PASSWORD_BYTES, "ł" * (MAX_PASSWORD_BYTES // 2), "€" * (MAX_PASSWORD_BYTES // 3)],
    ids=["ascii-72-chars", "2-byte-36-chars", "3-byte-24-chars"],
)
@pytest.mark.usefixtures("as_admin")
def test_password_of_72_bytes_is_accepted(
    service: UserService, repo: FakeRepo, password: str
) -> None:
    assert len(password.encode()) == MAX_PASSWORD_BYTES
    _create(service, password=password)
    assert check_password(password, repo.writes[0][1]["password_hash"])


@pytest.mark.parametrize(
    "password",
    ["p" * (MAX_PASSWORD_BYTES + 1), "ł" * (MAX_PASSWORD_BYTES // 2) + "p", "ł" * 37],
    ids=["ascii-73-chars", "2-byte-37-chars-73-bytes", "2-byte-37-chars-74-bytes"],
)
@pytest.mark.usefixtures("as_admin")
def test_password_over_72_bytes_is_refused(
    service: UserService, repo: FakeRepo, password: str
) -> None:
    assert len(password.encode()) > MAX_PASSWORD_BYTES
    with pytest.raises(UserCreateRefusedError):
        _create(service, password=password)
    assert repo.writes == []


@pytest.mark.usefixtures("as_admin")
def test_admin_role_is_accepted(service: UserService, repo: FakeRepo) -> None:
    _create(service, role="admin")
    assert repo.writes[0][1]["role"] == "admin"


# Scenario: Email is normalised
@pytest.mark.usefixtures("as_admin")
def test_email_normalised_and_password_hashed(service: UserService, repo: FakeRepo) -> None:
    result = _create(service, email="  A@X2.PL ")
    _, args = repo.writes[0]
    assert args["email"] == "a@x2.pl"
    assert args["password_hash"] != GOOD_PASSWORD
    assert args["password_hash"].startswith("$2")
    assert check_password(GOOD_PASSWORD, args["password_hash"])
    assert (args["role"], args["name"]) == ("user", "N")
    assert result["id"] == "U9"
    assert "password_hash" not in result


# QA-009: case and surrounding spaces are removed before the port sees the email
@pytest.mark.usefixtures("as_admin")
def test_email_case_and_spaces_normalised_before_port(service: UserService, repo: FakeRepo) -> None:
    _create(service, email=" A@B.com ")
    assert [args["email"] for name, args in repo.calls if name == "insert_user"] == ["a@b.com"]


@pytest.mark.usefixtures("as_admin")
def test_duplicate_from_port_propagates(service: UserService, repo: FakeRepo) -> None:
    def refuse(**_: str) -> UserRecord:
        raise UserCreateRefusedError("taken")

    repo.insert_user = refuse  # type: ignore[method-assign]
    with pytest.raises(UserCreateRefusedError):
        _create(service)


# Scenario: Actor id goes to the port
@pytest.mark.usefixtures("as_admin")
def test_actor_id_goes_to_insert_port(service: UserService, repo: FakeRepo) -> None:
    _create(service)
    (_, args) = repo.writes[0]
    assert args["actor_id"] == "A1"


@pytest.mark.usefixtures("as_admin")
def test_actor_deactivated_before_insert_is_refused_logged_and_not_audited(
    service: UserService, repo: FakeRepo, caplog: pytest.LogCaptureFixture
) -> None:
    """The store refuses an actor that is no longer an active admin in the write."""

    def refuse(**_: str) -> UserRecord:
        raise PrincipalRequiredError("The acting admin is not active.")

    repo.insert_user = refuse  # type: ignore[method-assign]
    caplog.set_level(logging.DEBUG)
    with pytest.raises(PrincipalRequiredError):
        _create(service)
    assert _refusals(caplog) == [
        {"actor_id": "A1", "action": "create_user", "error": "PrincipalRequiredError"}
    ]
    assert not [r for r in caplog.records if "target_id" in r.__dict__]


@pytest.mark.usefixtures("as_admin")
def test_actor_id_goes_to_port(service: UserService, repo: FakeRepo) -> None:
    assert service.deactivate_user("U2", admin_password=ADMIN_PASSWORD) is True
    assert repo.writes == [("deactivate_user", {"user_id": "U2", "actor_id": "A1"})]


@pytest.mark.parametrize(
    "error", [UserNotFoundError, SelfDeactivationError, LastAdminError, PrincipalRequiredError]
)
@pytest.mark.usefixtures("as_admin")
def test_port_errors_propagate(
    service: UserService, repo: FakeRepo, error: type[Exception]
) -> None:
    repo.deactivate_result = error("x")
    with pytest.raises(error):
        service.deactivate_user("U2", admin_password=ADMIN_PASSWORD)


@pytest.mark.usefixtures("as_admin")
def test_list_users_passes_the_page_and_returns_the_port_page(
    service: UserService, repo: FakeRepo
) -> None:
    assert repo.admin is not None
    page = service.list_users(search="a_%", offset=20, limit=10)
    assert page == UserPage((repo.admin,), 1)
    assert repo.calls[-1] == ("list_users", {"search": "a_%", "offset": 20, "limit": 10})


@pytest.mark.usefixtures("as_admin")
def test_find_user_returns_the_port_record_or_none(service: UserService, repo: FakeRepo) -> None:
    assert service.find_user("A1") == repo.admin
    assert service.find_user("U2") is None
    assert repo.calls[-1] == ("find_user", {"user_id": "U2"})


# Scenario: Logs and audit
_EXTRA_KEYS = ("actor_id", "target_id", "action", "changed", "error")


def _extras(record: logging.LogRecord) -> dict[str, Any]:
    """Return the ``extra`` fields of *record* that the service sets."""
    return {key: record.__dict__[key] for key in _EXTRA_KEYS if key in record.__dict__}


def _with_action(records: list[logging.LogRecord], action: str) -> list[dict[str, Any]]:
    return [_extras(r) for r in records if _extras(r).get("action") == action]


def _dumped(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [repr(r.__dict__) + r.getMessage() for r in caplog.records]


@pytest.mark.usefixtures("as_admin")
def test_logs_hold_no_password_or_hash(
    service: UserService, repo: FakeRepo, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    _create(service)
    service.deactivate_user("U2", admin_password=ADMIN_PASSWORD)
    password_hash = repo.writes[0][1]["password_hash"]
    assert not any(GOOD_PASSWORD in t or password_hash in t for t in _dumped(caplog))


@pytest.mark.usefixtures("as_admin")
def test_audit_holds_actor_target_and_change(
    service: UserService, repo: FakeRepo, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    _create(service)
    repo.deactivate_result = False
    service.deactivate_user("U2", admin_password=ADMIN_PASSWORD)
    assert _with_action(caplog.records, "create_user") == [
        {"actor_id": "A1", "target_id": "U9", "action": "create_user", "changed": True}
    ]
    assert _with_action(caplog.records, "deactivate_user") == [
        {"actor_id": "A1", "target_id": "U2", "action": "deactivate_user", "changed": False}
    ]


@pytest.mark.usefixtures("as_admin")
def test_failed_deactivate_emits_no_audit(
    service: UserService, repo: FakeRepo, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    repo.deactivate_result = LastAdminError("x")
    with pytest.raises(LastAdminError):
        service.deactivate_user("U2", admin_password=ADMIN_PASSWORD)
    assert not [r for r in caplog.records if "target_id" in r.__dict__]


# Scenario: Refusals are logged
def _refusals(caplog: pytest.LogCaptureFixture) -> list[dict[str, Any]]:
    return [_extras(r) for r in caplog.records if r.levelno == logging.WARNING]


@pytest.mark.parametrize(
    "error", [UserNotFoundError, SelfDeactivationError, LastAdminError, PrincipalRequiredError]
)
@pytest.mark.usefixtures("as_admin")
def test_port_refusal_is_logged_with_actor(
    service: UserService, repo: FakeRepo, caplog: pytest.LogCaptureFixture, error: type[Exception]
) -> None:
    repo.deactivate_result = error("detail-U2")
    with pytest.raises(error):
        service.deactivate_user("U2", admin_password=ADMIN_PASSWORD)
    assert _refusals(caplog) == [
        {"actor_id": "A1", "action": "deactivate_user", "error": error.__name__}
    ]
    assert not any("detail-U2" in text for text in _dumped(caplog))


def test_principal_refusal_is_logged_without_actor(
    service: UserService, caplog: pytest.LogCaptureFixture
) -> None:
    with (
        tenant_context(TENANT),
        principal_context(RequestPrincipal("a@x.pl", "user")),
        pytest.raises(PrincipalRequiredError),
    ):
        _create(service)
    assert _refusals(caplog) == [
        {"actor_id": None, "action": "create_user", "error": "PrincipalRequiredError"}
    ]


@pytest.mark.usefixtures("as_admin")
def test_create_refusal_log_holds_no_email_or_password(
    service: UserService, caplog: pytest.LogCaptureFixture
) -> None:
    with pytest.raises(UserCreateRefusedError):
        _create(service, email="secret-mail@x.pl", password=SHORT_PASSWORD)
    assert _refusals(caplog) == [
        {"actor_id": "A1", "action": "create_user", "error": "UserCreateRefusedError"}
    ]
    dumped = _dumped(caplog)
    assert not any("secret-mail" in t or SHORT_PASSWORD in t for t in dumped)


# QA-041: a duplicate refusal logs a WARNING without password, hash or email
@pytest.mark.usefixtures("as_admin")
def test_duplicate_refusal_log_holds_no_password_hash_or_email(
    service: UserService, repo: FakeRepo, caplog: pytest.LogCaptureFixture
) -> None:
    hashes: list[str] = []

    def refuse(
        *, email: str, password_hash: str, role: str, name: str, actor_id: str
    ) -> UserRecord:
        hashes.append(password_hash)
        raise UserCreateRefusedError(f"email {email} taken")

    repo.insert_user = refuse  # type: ignore[method-assign]
    caplog.set_level(logging.DEBUG)
    with pytest.raises(UserCreateRefusedError):
        _create(service, email="dup-mail@x.pl")
    assert _refusals(caplog) == [
        {"actor_id": "A1", "action": "create_user", "error": "UserCreateRefusedError"}
    ]
    assert len(hashes) == 1
    secrets = (GOOD_PASSWORD, hashes[0], "dup-mail", "$2")
    assert not any(s in t for t in _dumped(caplog) for s in secrets)


@pytest.mark.usefixtures("as_admin")
def test_refusal_text_equals_joined_rule_texts(
    service: UserService, limiter: FakeLimiter, repo: FakeRepo
) -> None:
    with pytest.raises(UserCreateRefusedError) as info:
        _create(service, email="abc", password=SHORT_PASSWORD)
    expected = "; ".join(create_input_problems("abc", SHORT_PASSWORD, "user", "N"))
    assert str(info.value) == expected
    assert len(limiter.hits) == 1
    assert repo.writes == []


# Scenario: Valid input still accepted
@pytest.mark.usefixtures("as_admin")
def test_valid_input_returns_new_record(service: UserService) -> None:
    assert _create(service)["email"] == "new@x.pl"


@pytest.mark.usefixtures("as_admin")
def test_password_rule_names_the_limits(service: UserService) -> None:
    with pytest.raises(UserCreateRefusedError) as caught:
        _create(service, password=SHORT_PASSWORD)
    assert str(MIN_PASSWORD_CHARS) in str(caught.value)
    assert str(MAX_PASSWORD_BYTES) in str(caught.value)


# Scenario: Service checks tenant then admin actor, then calls the store once
@pytest.mark.usefixtures("as_admin")
def test_activate_calls_store_once_with_actor(service: UserService, repo: FakeRepo) -> None:
    repo.activate_result = False
    assert service.activate_user("u-2", admin_password=ADMIN_PASSWORD) is False
    assert [c for c in repo.calls if c[0] == "activate_user"] == [
        ("activate_user", {"user_id": "u-2", "actor_id": "A1"})
    ]


# Scenario: Service refuses a non-admin caller
def test_activate_non_admin_is_refused_and_logged(
    service: UserService, repo: FakeRepo, caplog: pytest.LogCaptureFixture
) -> None:
    with (
        tenant_context(TENANT),
        principal_context(RequestPrincipal("a@x.pl", "user")),
        pytest.raises(PrincipalRequiredError),
    ):
        service.activate_user("u-2", admin_password=ADMIN_PASSWORD)
    assert repo.calls == []
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert [r.__dict__["action"] for r in warnings] == ["activate_user"]


@pytest.mark.usefixtures("as_admin")
def test_activate_audit_and_port_refusal(
    service: UserService, repo: FakeRepo, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    service.activate_user("U2", admin_password=ADMIN_PASSWORD)
    assert _with_action(caplog.records, "activate_user") == [
        {"actor_id": "A1", "target_id": "U2", "action": "activate_user", "changed": True}
    ]
    repo.activate_result = UserNotFoundError("x")
    with pytest.raises(UserNotFoundError):
        service.activate_user("U3", admin_password=ADMIN_PASSWORD)
    assert len(_with_action(caplog.records, "activate_user")) == 2


# Scenario: Service order
@pytest.mark.usefixtures("as_admin")
def test_set_role_checks_actor_then_calls_store_and_audits(
    service: UserService, repo: FakeRepo, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    assert service.set_role("u-2", "admin", admin_password=ADMIN_PASSWORD) is True
    assert [name for name, _ in repo.calls] == [
        "find_active_admin",
        "admin_password_hash",
        "set_role",
    ]
    assert repo.writes == [("set_role", {"user_id": "u-2", "role": "admin", "actor_id": "A1"})]
    audit = [r for r in caplog.records if r.__dict__.get("action") == "promote_user"]
    assert len(audit) == 1
    assert audit[0].__dict__["changed"] is True
    assert audit[0].__dict__["role"] == "admin"


# Scenario: Invalid role
@pytest.mark.usefixtures("as_admin")
def test_set_role_invalid_role_is_refused_before_store(
    service: UserService, repo: FakeRepo
) -> None:
    with pytest.raises(UserCreateRefusedError):
        service.set_role("u-2", "owner", admin_password=ADMIN_PASSWORD)
    assert [name for name, _ in repo.calls] == ["find_active_admin", "admin_password_hash"]


def test_role_action_names() -> None:
    assert (role_action("admin"), role_action("user")) == ("promote_user", "demote_user")


# Scenario: Self change is a known refusal
@pytest.mark.usefixtures("as_admin")
def test_set_role_self_change_propagates_and_is_logged(
    service: UserService, repo: FakeRepo, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    repo.set_role_result = SelfRoleChangeError("x")
    with pytest.raises(SelfRoleChangeError):
        service.set_role("A1", "user", admin_password=ADMIN_PASSWORD)
    assert _refusals(caplog) == [
        {"actor_id": "A1", "action": "demote_user", "error": "SelfRoleChangeError"}
    ]


# QA-049: a refused set_role is logged at WARNING without hash or raw error text
@pytest.mark.usefixtures("as_admin")
def test_set_role_refusal_log_has_no_hash_or_raw_text(
    service: UserService, repo: FakeRepo, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    repo.set_role_result = SelfRoleChangeError("detail-R9")
    with pytest.raises(SelfRoleChangeError):
        service.set_role("A1", "user", admin_password=ADMIN_PASSWORD)
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert _extras(warnings[0]) == {
        "actor_id": "A1",
        "action": "demote_user",
        "error": "SelfRoleChangeError",
    }
    assert not any("detail-R9" in t or "password_hash" in t for t in _dumped(caplog))


# QA-050: the audit log carries the new role for a promotion and a demotion
def _with_role(records: list[logging.LogRecord]) -> list[logging.LogRecord]:
    return [r for r in records if "role" in r.__dict__]


@pytest.mark.parametrize("role", ["admin", "user"])
@pytest.mark.usefixtures("as_admin")
def test_set_role_audit_records_the_role(
    service: UserService, caplog: pytest.LogCaptureFixture, role: str
) -> None:
    caplog.set_level(logging.DEBUG)
    assert service.set_role("u-2", role, admin_password=ADMIN_PASSWORD) is True
    audit = _with_role(caplog.records)
    assert len(audit) == 1
    assert audit[0].__dict__["role"] == role
    assert audit[0].__dict__["action"] == role_action(role)


# --- reset_password --------------------------------------------------------------

NEW_PASSWORD = "brand-new-pass-9"  # noqa: S105


def _reset_service(repo: FakeRepo) -> tuple[UserService, FakeLimiter, FakeLimiter]:
    create, reset = FakeLimiter(log=repo.calls), FakeLimiter(log=repo.calls)
    return UserService(repo, create, reset, FakeLimiter()), create, reset


def _store_calls(repo: FakeRepo) -> list[str]:
    return [name for name, _ in repo.calls if name == "reset_password"]


@pytest.mark.usefixtures("as_admin")
def test_reset_valid_hits_reset_limiter_only(
    service: UserService, repo: FakeRepo, limiter: FakeLimiter, reset_limiter: FakeLimiter
) -> None:
    assert service.reset_password("U2", NEW_PASSWORD, admin_password=ADMIN_PASSWORD) is None
    assert reset_limiter.hits == ["A1"]
    assert limiter.hits == []
    assert len(repo.writes) == 1


@pytest.mark.usefixtures("as_admin")
def test_create_hits_only_create_limiter(
    service: UserService, limiter: FakeLimiter, reset_limiter: FakeLimiter
) -> None:
    _create(service)
    assert limiter.hits == ["A1"]
    assert reset_limiter.hits == []


@pytest.mark.usefixtures("as_admin")
def test_reset_own_row_runs_nothing_after(
    service: UserService, repo: FakeRepo, reset_limiter: FakeLimiter
) -> None:
    with pytest.raises(SelfPasswordResetError):
        service.reset_password("A1", NEW_PASSWORD, admin_password=ADMIN_PASSWORD)
    assert reset_limiter.hits == []
    assert _store_calls(repo) == []


@pytest.mark.usefixtures("as_admin")
def test_reset_broken_rule_not_counted(
    service: UserService, repo: FakeRepo, reset_limiter: FakeLimiter
) -> None:
    with pytest.raises(UserCreateRefusedError) as info:
        service.reset_password("U2", SHORT_PASSWORD, admin_password=ADMIN_PASSWORD)
    assert str(info.value) == PASSWORD_RULE
    assert reset_limiter.hits == []
    assert _store_calls(repo) == []


@pytest.mark.usefixtures("as_admin")
def test_reset_throttled_no_store_call(
    service: UserService, repo: FakeRepo, reset_limiter: FakeLimiter
) -> None:
    reset_limiter.allow = False
    with pytest.raises(UserCreateThrottledError):
        service.reset_password("U2", NEW_PASSWORD, admin_password=ADMIN_PASSWORD)
    assert reset_limiter.hits == ["A1"]
    assert _store_calls(repo) == []


@pytest.mark.usefixtures("as_admin")
def test_reset_redis_error_propagates(
    service: UserService, repo: FakeRepo, reset_limiter: FakeLimiter
) -> None:
    reset_limiter.allow = RedisError("down")
    with pytest.raises(RedisError):
        service.reset_password("U2", NEW_PASSWORD, admin_password=ADMIN_PASSWORD)
    assert _store_calls(repo) == []


@pytest.mark.usefixtures("as_admin")
def test_reset_call_order(repo: FakeRepo) -> None:
    service, _, _ = _reset_service(repo)
    service.reset_password("U2", NEW_PASSWORD, admin_password=ADMIN_PASSWORD)
    assert [name for name, _ in repo.calls] == [
        "find_active_admin",
        "admin_password_hash",
        "hit",
        "reset_password",
    ]


@pytest.mark.usefixtures("as_admin")
def test_reset_store_gets_bcrypt_hash(service: UserService, repo: FakeRepo) -> None:
    service.reset_password("U2", NEW_PASSWORD, admin_password=ADMIN_PASSWORD)
    password_hash = repo.writes[0][1]["password_hash"]
    assert password_hash != NEW_PASSWORD
    assert password_hash.startswith("$2")
    assert check_password(NEW_PASSWORD, password_hash)


@pytest.mark.usefixtures("as_admin")
def test_reset_other_admin_passes_actor_id(service: UserService, repo: FakeRepo) -> None:
    service.reset_password("U7", NEW_PASSWORD, admin_password=ADMIN_PASSWORD)
    (_, args) = repo.writes[0]
    assert (args["user_id"], args["actor_id"]) == ("U7", "A1")


@pytest.mark.parametrize("tenant", [None, ""])
def test_reset_no_tenant(service: UserService, repo: FakeRepo, tenant: str | None) -> None:
    with (
        tenant_context(tenant),
        principal_context(RequestPrincipal("a@x.pl", "admin")),
        pytest.raises(PrincipalRequiredError),
    ):
        service.reset_password("U2", NEW_PASSWORD, admin_password=ADMIN_PASSWORD)
    assert repo.calls == []


def test_reset_non_admin(service: UserService, repo: FakeRepo) -> None:
    with (
        tenant_context(TENANT),
        principal_context(RequestPrincipal("a@x.pl", "user")),
        pytest.raises(PrincipalRequiredError),
    ):
        service.reset_password("U2", NEW_PASSWORD, admin_password=ADMIN_PASSWORD)
    assert _store_calls(repo) == []


@pytest.mark.parametrize("error", [UserNotFoundError, SelfPasswordResetError])
@pytest.mark.usefixtures("as_admin")
def test_reset_store_errors_propagate(
    service: UserService, repo: FakeRepo, error: type[Exception]
) -> None:
    repo.reset_result = error("x")
    with pytest.raises(error):
        service.reset_password("U2", NEW_PASSWORD, admin_password=ADMIN_PASSWORD)


@pytest.mark.usefixtures("as_admin")
def test_reset_audit_has_action_and_changed(
    service: UserService, repo: FakeRepo, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    repo.reset_result = False
    service.reset_password("U2", NEW_PASSWORD, admin_password=ADMIN_PASSWORD)
    assert _with_action(caplog.records, "reset_password") == [
        {"actor_id": "A1", "target_id": "U2", "action": "reset_password", "changed": False}
    ]
    assert not [r for r in caplog.records if "role" in r.__dict__]


@pytest.mark.parametrize(
    ("exc_type", "target", "password"),
    [
        (SelfPasswordResetError, "A1", NEW_PASSWORD),
        (UserCreateRefusedError, "U2", SHORT_PASSWORD),
    ],
)
@pytest.mark.usefixtures("as_admin")
def test_reset_logs_no_secret(
    service: UserService,
    repo: FakeRepo,
    reset_limiter: FakeLimiter,
    caplog: pytest.LogCaptureFixture,
    exc_type: type[Exception],
    target: str,
    password: str,
) -> None:
    caplog.set_level(logging.DEBUG)
    service.reset_password("U2", NEW_PASSWORD, admin_password=ADMIN_PASSWORD)
    with pytest.raises(exc_type):
        service.reset_password(target, password, admin_password=ADMIN_PASSWORD)
    reset_limiter.allow = False
    with pytest.raises(UserCreateThrottledError):
        service.reset_password("U2", NEW_PASSWORD, admin_password=ADMIN_PASSWORD)
    reset_limiter.allow = RedisError("down")
    with pytest.raises(RedisError):
        service.reset_password("U2", NEW_PASSWORD, admin_password=ADMIN_PASSWORD)
    reset_limiter.allow = True
    repo.reset_result = UserNotFoundError("x")
    with pytest.raises(UserNotFoundError):
        service.reset_password("U2", NEW_PASSWORD, admin_password=ADMIN_PASSWORD)
    hashes = [a["password_hash"] for _, a in repo.calls if "password_hash" in a]
    assert hashes
    secrets = (NEW_PASSWORD, SHORT_PASSWORD, *hashes)
    for record in caplog.records:
        texts = [record.getMessage(), *(str(v) for v in record.__dict__.values())]
        assert not any(s in t for s in secrets for t in texts)
    refused = [r.__dict__["error"] for r in caplog.records if r.levelno == logging.WARNING]
    assert refused == [exc_type.__name__, "UserCreateThrottledError", "UserNotFoundError"]

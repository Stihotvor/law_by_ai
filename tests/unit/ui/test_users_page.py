"""Streamlit users page: admin guard, create form, user table and deactivate action.

No database and no Redis: ``core.users.UserService`` is replaced with a fake
service, ``ui.components.auth._store`` (behind ``get_store``) with a sentinel,
so no ``PostgreSQLStore`` is built, and ``_redis_client`` (behind ``get_redis``)
with another sentinel.
"""

from __future__ import annotations

import ast
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
import streamlit as st
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy.exc import OperationalError
from streamlit.proto.TextInput_pb2 import TextInput as TextInputProto
from streamlit.testing.v1 import AppTest
from streamlit.util import calc_hash

from core.security import PrincipalRequiredError
from core.security.passwords import MAX_PASSWORD_BYTES, MIN_PASSWORD_CHARS
from core.users import (
    MAX_NAME_CHARS,
    PASSWORD_RULE,
    LastAdminError,
    SelfDeactivationError,
    SelfPasswordResetError,
    SelfRoleChangeError,
    StepUpFailedError,
    StepUpThrottledError,
    UserCreateRefusedError,
    UserCreateThrottledError,
    UserNotFoundError,
    UserPage,
    UserRecord,
)

SRC = Path(__file__).resolve().parents[3] / "src"
PAGE = str(SRC / "ui" / "views" / "users.py")
APP = str(SRC / "ui" / "app.py")
STORE = object()
REDIS = object()
PASSWORD = "very-secret-password-1"  # noqa: S105 (test value)
HASH = "$2b$12$abcdefghijklmnopqrstuuSECRETHASHVALUEabcdefghijklmnop"
ADMIN_REQUIRED = "Admin role required."
NO_ACCESS = "You do not have access to this page."
DB_ERROR = (
    "Database error. The action may have succeeded. Check the user list before you try again."
)
PW_KEY = "new_user_initial_cred"
EMAIL_RULE = "email must hold one @ and at most 256 characters"
NAME_RULE = "name must hold at most 256 characters"
ROLE_RULE = "role is not valid"
CONFIRM_KEY = "users_pending_action"
RESET_KEY = "users_reset_cred"
CREATE_OWN_KEY = "users_create_own_cred"
PANEL_OWN_KEY = "users_panel_own_cred"
OWN_PW = "own-admin-pass-1"
OWN_RULE = "your own password is required"
RESET_DONE = "Password reset. The user must log in again with the new password."


def _record(uid: str, email: str, role: str = "user", *, active: bool = True) -> UserRecord:
    return {
        "id": uid,
        "tenant_id": "t-1",
        "email": email,
        "role": role,
        "name": email.split("@")[0],
        "is_active": active,
    }


@dataclass
class FakeService:
    """Stand-in for ``UserService``: records calls and raises configured errors."""

    users: list[Any] = field(default_factory=list)
    list_error: Exception | None = None
    list_calls: list[tuple[str, int, int]] = field(default_factory=list)
    find_calls: list[str] = field(default_factory=list)
    create_error: Exception | None = None
    refuse_create: bool = False
    deactivate_error: Exception | None = None
    set_role_error: Exception | None = None
    activate_error: Exception | None = None
    reset_error: Exception | None = None
    resets: list[tuple[str, str]] = field(default_factory=list)
    erased: list[str] = field(default_factory=list)
    erase_error: Exception | None = None
    activated: list[str] = field(default_factory=list)
    role_calls: list[tuple[str, str]] = field(default_factory=list)
    created: list[tuple[str, str, str, str]] = field(default_factory=list)
    deactivated: list[str] = field(default_factory=list)
    repos: list[object] = field(default_factory=list)
    own_passwords: list[str] = field(default_factory=list)
    limiters: list[object] = field(default_factory=list)
    reset_limiters: list[object] = field(default_factory=list)
    step_up_limiters: list[object] = field(default_factory=list)

    def __call__(
        self, repo: object, limiter: object, reset_limiter: object, step_up_limiter: object
    ) -> FakeService:
        self.repos.append(repo)
        self.limiters.append(limiter)
        self.reset_limiters.append(reset_limiter)
        self.step_up_limiters.append(step_up_limiter)
        return self

    def list_users(self, *, search: str = "", offset: int = 0, limit: int = 20) -> UserPage:
        self.list_calls.append((search, offset, limit))
        if self.list_error is not None:
            raise self.list_error
        found = [u for u in self.users if search in u["email"]]
        return UserPage(tuple(found[offset : offset + limit]), len(found))

    def find_user(self, user_id: str) -> UserRecord | None:
        self.find_calls.append(user_id)
        return next((u for u in self.users if u["id"] == user_id), None)

    def create_user(
        self, email: str, password: str, role: str, name: str, *, admin_password: str
    ) -> UserRecord:
        self.own_passwords.append(admin_password)
        if self.refuse_create:
            pytest.fail("create_user must not run")
        self.created.append((email, password, role, name))
        if self.create_error is not None:
            raise self.create_error
        return _record("u-new", email, role)

    def deactivate_user(self, user_id: str, *, admin_password: str) -> bool:
        self.own_passwords.append(admin_password)
        self.deactivated.append(user_id)
        if self.deactivate_error is not None:
            raise self.deactivate_error
        return True

    def activate_user(self, user_id: str, *, admin_password: str) -> bool:
        self.own_passwords.append(admin_password)
        self.activated.append(user_id)
        if self.activate_error is not None:
            raise self.activate_error
        return True

    def reset_password(self, user_id: str, password: str, *, admin_password: str) -> None:
        self.own_passwords.append(admin_password)
        self.resets.append((user_id, password))
        if self.reset_error is not None:
            raise self.reset_error

    def erase_user_data(self, user_id: str, *, admin_password: str) -> bool:
        self.own_passwords.append(admin_password)
        self.erased.append(user_id)
        if self.erase_error is not None:
            raise self.erase_error
        return True

    def set_role(self, user_id: str, role: str, *, admin_password: str) -> bool:
        self.own_passwords.append(admin_password)
        self.role_calls.append((user_id, role))
        if self.set_role_error is not None:
            raise self.set_role_error
        return True


@pytest.fixture
def service() -> Iterator[FakeService]:
    fake = FakeService(
        users=[
            _record("u-1", "admin@x.com", "admin"),
            _record("u-2", "bob@x.com"),
            _record("u-3", "gone@x.com", active=False),
        ]
    )
    with (
        patch("core.users.UserService", fake),
        patch("ui.components.auth._store", lambda: STORE),
        patch("ui.components.auth._redis_client", lambda: REDIS),
    ):
        yield fake


def _page(role: str | None = "admin") -> AppTest:
    at = AppTest.from_file(PAGE)
    if role is not None:
        at.session_state["user"] = {"role": role, "id": "u-1"}
    return at.run()


def _fill(at: AppTest, email: str = "new@x.com", role: str = "user") -> AppTest:
    at.text_input(key="new_user_email").input(email)
    at.text_input(key="new_user_name").input("New")
    at.selectbox(key="new_user_role").select(role)
    at.text_input(key=PW_KEY).input(PASSWORD)
    at.text_input(key=CREATE_OWN_KEY).input(OWN_PW)
    next(b for b in at.button if b.label == "Create user").click()
    return at


def _create(at: AppTest, email: str = "new@x.com", role: str = "user") -> AppTest:
    return _fill(at, email, role).run()


def _confirm(at: AppTest, action: str, user_id: str, own: str = OWN_PW) -> AppTest:
    """Type the own password in the open panel and press Confirm."""
    at.text_input(key=PANEL_OWN_KEY).input(own)
    at.button(key=f"confirm_{action}_{user_id}").click()
    return at.run()


def _deactivate(at: AppTest, user_id: str) -> AppTest:
    at.button(key=f"deactivate_{user_id}").click()
    return _confirm(at.run(), "deactivate", user_id)


def _all_text(at: AppTest) -> str:
    elements = [*at.markdown, *at.text, *at.error, *at.success, *at.warning, *at.caption]
    return " ".join(str(e.value) for e in elements)


def _deactivate_keys(at: AppTest) -> set[str]:
    return {b.key for b in at.button if b.key and b.key.startswith("deactivate_")}


# --- guard ----------------------------------------------------------------------


@pytest.mark.parametrize("role", ["user", None])
def test_non_admin_sees_admin_required_and_service_is_not_called(
    role: str | None, home_link: MagicMock
) -> None:
    factory = MagicMock()
    with (
        patch("core.users.UserService", factory),
        patch("ui.components.auth._store") as store,
        patch("ui.components.auth._redis_client") as redis_client,
    ):
        at = _page(role)
    assert [w.value for w in at.warning] == [NO_ACCESS]
    home_link.assert_called_once_with("app.py", label="Home")
    factory.assert_not_called()
    store.assert_not_called()
    redis_client.assert_not_called()
    assert len(at.button) == 0
    assert len(at.text_input) == 0


def test_demoted_session_cannot_create(service: FakeService) -> None:
    """The action runs after ``require_admin``: a session demoted before submit is stopped."""
    at = _fill(_page())
    at.session_state["user"] = {"role": "user"}
    at = at.run()
    assert service.created == []
    assert [w.value for w in at.warning] == [NO_ACCESS]


def test_demoted_session_cannot_deactivate(service: FakeService) -> None:
    at = _page()
    at.button(key="deactivate_u-2").click()
    at.run()
    at.button(key="confirm_deactivate_u-2").click()
    at.session_state["user"] = {"role": "user", "id": "u-1"}
    at = at.run()
    assert service.deactivated == []
    assert [w.value for w in at.warning] == [NO_ACCESS]


# --- list -----------------------------------------------------------------------


def test_admin_sees_users_and_service_gets_the_store(service: FakeService) -> None:
    at = _page()
    assert not at.exception
    text = _all_text(at)
    for email in ("admin@x.com", "bob@x.com", "gone@x.com"):
        assert email in text
    assert service.repos
    assert all(repo is STORE for repo in service.repos)


def test_deactivate_button_only_for_active_users(service: FakeService) -> None:
    at = _page()
    assert _deactivate_keys(at) == {"deactivate_u-2"}


def test_table_never_shows_password_hash(service: FakeService) -> None:
    service.users = [{**_record("u-9", "leak@x.com"), "password_hash": HASH}]
    at = _page()
    assert "leak@x.com" in _all_text(at)
    assert HASH not in _all_text(at)
    assert "password_hash" not in _all_text(at)


def test_list_db_error_shows_generic_message(service: FakeService) -> None:
    service.list_error = OperationalError("SELECT secret_sql FROM users", {}, Exception("boom"))
    at = _page()
    assert not at.exception
    assert [e.value for e in at.error] == [DB_ERROR]
    assert "secret_sql" not in _all_text(at)
    assert "Traceback" not in _all_text(at)


def test_list_unexpected_error_shows_generic_message_and_logs_only_the_class_name(
    service: FakeService, caplog: pytest.LogCaptureFixture
) -> None:
    service.list_error = RuntimeError("bug with secret detail")
    at = _page()
    assert not at.exception
    assert [e.value for e in at.error] == [DB_ERROR]
    text = _all_text(at)
    assert "secret detail" not in text
    assert "Traceback" not in text
    logged = " ".join(r.getMessage() for r in caplog.records)
    assert "RuntimeError" in logged
    assert "secret detail" not in logged
    assert all(r.exc_info is None and r.exc_text is None for r in caplog.records)


def test_list_principal_error_shows_fixed_message(service: FakeService) -> None:
    service.list_error = PrincipalRequiredError("request principal is not an active admin")
    at = _page()
    assert [e.value for e in at.error] == [ADMIN_REQUIRED]
    assert "active admin" not in _all_text(at)


# --- create ---------------------------------------------------------------------


def test_create_calls_service_and_shows_success(service: FakeService) -> None:
    at = _create(_page(), "new@x.com", "admin")
    assert not at.exception
    assert service.created == [("new@x.com", PASSWORD, "admin", "New")]
    assert len(at.success) == 1
    assert len(at.error) == 0


def test_role_select_offers_admin_and_user(service: FakeService) -> None:
    at = _page()
    assert set(at.selectbox(key="new_user_role").options) == {"admin", "user"}


def test_form_has_no_tenant_field(service: FakeService) -> None:
    at = _page()
    labels = [t.label.lower() for t in at.text_input]
    assert not any("tenant" in label for label in labels)


@pytest.mark.parametrize("error", [None, UserCreateRefusedError("duplicate")])
def test_password_is_cleared_and_never_shown(service: FakeService, error: Exception | None) -> None:
    service.create_error = error
    at = _create(_page())
    assert at.text_input(key=PW_KEY).value == ""
    assert PASSWORD not in _all_text(at)


def test_password_is_cleared_for_the_next_submit(service: FakeService) -> None:
    service.create_error = UserCreateRefusedError("duplicate")
    at = _create(_page())
    next(b for b in at.button if b.label == "Create user").click()
    at.run()
    assert service.created == [("new@x.com", PASSWORD, "user", "New")]
    assert at.error
    assert "password needs" in " ".join(str(e.value) for e in at.error)


def test_password_help_names_the_limits(service: FakeService) -> None:
    help_text = str(_page().text_input(key=PW_KEY).help)
    assert str(MIN_PASSWORD_CHARS) in help_text
    assert str(MAX_PASSWORD_BYTES) in help_text


def test_duplicate_email_shows_fixed_message(service: FakeService) -> None:
    service.create_error = UserCreateRefusedError("email taken in tenant t-1")
    at = _create(_page())
    assert [e.value for e in at.error] == ["Cannot create this user."]
    assert "t-1" not in _all_text(at)


def _submit(at: AppTest, email: str, password: str, name: str = "New") -> AppTest:
    at.text_input(key="new_user_email").input(email)
    at.text_input(key="new_user_name").input(name)
    at.text_input(key=PW_KEY).input(password)
    at.text_input(key=CREATE_OWN_KEY).input(OWN_PW)
    next(b for b in at.button if b.label == "Create user").click()
    return at.run()


def _errors(at: AppTest) -> str:
    return " ".join(str(e.value) for e in at.error)


# QA-017..027: each invalid input shows its reason, no create call, no generic text
@pytest.mark.parametrize(
    ("email", "password", "name", "reason"),
    [
        ("", PASSWORD, "New", EMAIL_RULE),
        ("no-at.example", PASSWORD, "New", EMAIL_RULE),
        ("a@@x.com", PASSWORD, "New", EMAIL_RULE),
        ("a" * 252 + "@x.com", PASSWORD, "New", EMAIL_RULE),
        ("new@x.com", "p" * (MIN_PASSWORD_CHARS - 1), "New", PASSWORD_RULE),
        ("new@x.com", "p" * (MAX_PASSWORD_BYTES + 1), "New", PASSWORD_RULE),
        ("new@x.com", "ł" * 37, "New", PASSWORD_RULE),
        ("new@x.com", PASSWORD, "n" * (MAX_NAME_CHARS + 1), NAME_RULE),
    ],
    ids=[
        "empty-email",
        "no-at",
        "two-ats",
        "long-email",
        "short-pw",
        "73-byte-pw",
        "74-byte-multibyte-pw",
        "long-name",
    ],
)
def test_invalid_input_shows_its_reason_and_no_trace(
    service: FakeService, email: str, password: str, name: str, reason: str
) -> None:
    service.refuse_create = True
    at = _submit(_page(), email, password, name)
    assert not at.exception
    assert reason in _errors(at)
    assert "Cannot create this user." not in _errors(at)
    assert "Traceback" not in _all_text(at)


def test_page_problems_show_every_reason_in_one_render(service: FakeService) -> None:
    service.refuse_create = True
    at = _submit(_page(), "abc", "short", "n" * 257)
    assert [e.value for e in at.error] == [f"- {r}" for r in (EMAIL_RULE, NAME_RULE, PASSWORD_RULE)]
    order = [getattr(node, "label", getattr(node, "value", None)) for node in at.main]
    for label, reason in (("Email", EMAIL_RULE), ("Name", NAME_RULE), ("Password", PASSWORD_RULE)):
        assert order[order.index(label) + 1] == f"- {reason}"
    assert service.created == []
    text = _all_text(at)
    assert "abc" not in text.replace("abcdef", "")
    assert "n" * 257 not in text
    assert "short" not in text


def test_failed_page_check_keeps_input_and_clears_password(service: FakeService) -> None:
    service.refuse_create = True
    at = _page()
    at.selectbox(key="new_user_role").select("admin")
    at = _submit(at, "abc", "short", "Ann")
    assert at.text_input(key="new_user_email").value == "abc"
    assert at.text_input(key="new_user_name").value == "Ann"
    assert at.selectbox(key="new_user_role").value == "admin"
    assert at.text_input(key=PW_KEY).value == ""


def test_email_is_normalised_before_the_check(service: FakeService) -> None:
    at = _submit(_page(), "  New@X.com  ", PASSWORD)
    assert "email must hold" not in _errors(at)
    assert len(service.created) == 1


def test_valid_create_empties_the_form(service: FakeService) -> None:
    at = _page()
    at.selectbox(key="new_user_role").select("admin")
    at = _submit(at, "new@x.com", PASSWORD, "Nina")
    assert len(service.created) == 1
    assert at.text_input(key="new_user_email").value == ""
    assert at.text_input(key="new_user_name").value == ""
    assert at.text_input(key=PW_KEY).value == ""
    assert at.selectbox(key="new_user_role").value == "user"


def test_service_refusal_keeps_input_and_clears_password(service: FakeService) -> None:
    service.create_error = UserCreateRefusedError("taken")
    at = _page()
    at.selectbox(key="new_user_role").select("admin")
    at = _submit(at, "new@x.com", PASSWORD, "Nina")
    assert [e.value for e in at.error] == ["Cannot create this user."]
    assert at.text_input(key="new_user_email").value == "new@x.com"
    assert at.text_input(key="new_user_name").value == "Nina"
    assert at.selectbox(key="new_user_role").value == "admin"
    assert at.text_input(key=PW_KEY).value == ""


def test_empty_name_is_allowed(service: FakeService) -> None:
    at = _submit(_page(), "new@x.com", PASSWORD, "")
    assert not at.error
    assert len(service.created) == 1


def test_page_problem_drops_the_pending_confirm(service: FakeService) -> None:
    at = _page()
    at.button(key="deactivate_u-2").click()
    at.run()
    at = _submit(at, "abc", PASSWORD)
    assert CONFIRM_KEY not in at.session_state


def test_page_problem_logs_count_without_input(
    service: FakeService, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("INFO")
    _submit(_page(), "secret-typo", "short")
    logged = " ".join(r.getMessage() for r in caplog.records)
    assert "secret-typo" not in logged
    assert "short" not in logged.replace("shortcut", "")


def test_bad_role_cannot_be_chosen(service: FakeService) -> None:
    """The role widget sends an option index, so a role outside the list cannot be sent."""
    at = _page()
    at.selectbox(key="new_user_role").select("root")
    at.text_input(key=PW_KEY).input(PASSWORD)
    next(b for b in at.button if b.label == "Create user").click()
    with pytest.raises(ValueError, match="'root' is not in list"):
        at.run()
    assert service.created == []


def test_redis_error_on_create_shows_fixed_unavailable_message(service: FakeService) -> None:
    """QA-033: no raw error text; the password is cleared."""
    service.create_error = RedisConnectionError("valkey down at 10.0.0.1")
    at = _create(_page())
    assert not at.exception
    assert [e.value for e in at.error] == ["User creation unavailable. Try again later."]
    assert "valkey" not in _all_text(at)
    assert "10.0.0.1" not in _all_text(at)
    assert at.text_input(key=PW_KEY).value == ""


def test_page_rejected_input_makes_no_service_call_and_no_limiter_hit(
    service: FakeService,
) -> None:
    """QA-035: page typos never reach the service or the create limiter."""
    limiter = MagicMock()
    with patch("core.security.actor_throttle.ActorThrottle", lambda *a, **k: limiter):
        at = _page()
        for email in ("abc", "a@@b", ""):
            at = _submit(at, email, PASSWORD)
    assert service.created == []
    assert service.limiters
    assert all(item is limiter for item in service.limiters)
    assert limiter.mock_calls == []


def test_service_gets_three_throttles(
    service: FakeService, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One per prefix: two with the create limit values, the step-up with the login values."""
    monkeypatch.setenv("LOGIN_MAX_FAILURES", "4")
    monkeypatch.setenv("LOGIN_WINDOW_SECONDS", "300")
    monkeypatch.setenv("USER_CREATE_MAX", "7")
    monkeypatch.setenv("USER_CREATE_WINDOW_SECONDS", "120")
    built: list[tuple[Any, ...]] = []

    def build(*args: Any) -> object:
        built.append(args[1:])
        return object()

    with patch("core.security.actor_throttle.ActorThrottle", build):
        _page()
    assert built == [
        (7, 120, "user:create:"),
        (7, 120, "user:reset:"),
        (4, 300, "user:stepup:"),
    ]
    assert len(service.reset_limiters) == 1
    assert service.reset_limiters[0] is not service.limiters[0]
    assert service.step_up_limiters[0] not in (service.limiters[0], service.reset_limiters[0])


def test_create_db_error_shows_generic_message_without_raw_text(service: FakeService) -> None:
    service.create_error = OperationalError(
        "INSERT INTO users (password_hash) VALUES (%(h)s)", {"h": HASH}, Exception("boom")
    )
    at = _create(_page())
    assert not at.exception
    assert [e.value for e in at.error] == [DB_ERROR]
    text = _all_text(at)
    assert "Traceback" not in text
    assert "INSERT" not in text
    assert HASH not in text


# --- deactivate -----------------------------------------------------------------


def test_deactivate_calls_service_with_row_id(service: FakeService) -> None:
    at = _deactivate(_page(), "u-2")
    assert not at.exception
    assert service.deactivated == ["u-2"]
    assert len(at.success) == 1


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (UserNotFoundError("u-2"), "User not found."),
        (SelfDeactivationError("u-2"), "You cannot deactivate yourself."),
        (LastAdminError("t-1"), "Cannot remove the last admin."),
        (SelfRoleChangeError("u-2"), "You cannot change your own role."),
        (PrincipalRequiredError("no tenant is set"), ADMIN_REQUIRED),
        (OperationalError("UPDATE users raw detail", {}, Exception("boom")), DB_ERROR),
    ],
)
def test_deactivate_errors_show_fixed_messages(
    service: FakeService, error: Exception, message: str
) -> None:
    service.deactivate_error = error
    at = _deactivate(_page(), "u-2")
    assert not at.exception
    assert [e.value for e in at.error] == [message]
    assert str(error) not in _all_text(at)
    assert "Traceback" not in _all_text(at)


def test_db_error_logs_only_the_class_name(
    service: FakeService, caplog: pytest.LogCaptureFixture
) -> None:
    service.create_error = OperationalError(
        "INSERT INTO users (password_hash) VALUES (%(h)s)", {"h": HASH}, Exception("boom")
    )
    _create(_page())
    logged = " ".join(r.getMessage() for r in caplog.records)
    assert "OperationalError" in logged
    assert "INSERT" not in logged
    assert HASH not in logged


def test_unexpected_error_shows_generic_message_and_logs_only_the_class_name(
    service: FakeService, caplog: pytest.LogCaptureFixture
) -> None:
    service.deactivate_error = RuntimeError("bug with secret detail")
    at = _deactivate(_page(), "u-2")
    assert not at.exception
    assert [e.value for e in at.error] == [DB_ERROR]
    text = _all_text(at)
    assert "secret detail" not in text
    assert "Traceback" not in text
    logged = " ".join(r.getMessage() for r in caplog.records)
    assert "RuntimeError" in logged
    assert "secret detail" not in logged
    assert all(r.exc_info is None and r.exc_text is None for r in caplog.records)


# --- own row and confirm step ---------------------------------------------------


def _texts(at: AppTest) -> list[str]:
    return [str(t.value) for t in at.text]


def test_own_row_has_no_button_and_shows_you(service: FakeService) -> None:
    at = _page()
    assert "deactivate_u-1" not in _deactivate_keys(at)
    assert "you" in _texts(at)


def test_other_active_rows_show_full_label(service: FakeService) -> None:
    at = _page()
    assert at.button(key="deactivate_u-2").label == "Deactivate"


def test_missing_session_id_keeps_the_button(service: FakeService) -> None:
    at = AppTest.from_file(PAGE)
    at.session_state["user"] = {"role": "admin"}
    at = at.run()
    assert "deactivate_u-2" in _deactivate_keys(at)


def test_confirm_calls_service_once(service: FakeService) -> None:
    at = _deactivate(_page(), "u-2")
    assert service.deactivated == ["u-2"]
    assert CONFIRM_KEY not in at.session_state


def test_deactivate_alone_does_not_call_service(service: FakeService) -> None:
    at = _page()
    at.button(key="deactivate_u-2").click()
    at.run()
    assert "Deactivate bob@x.com?" in _texts(at)
    assert service.deactivated == []


def test_cancel_drops_the_key(service: FakeService) -> None:
    at = _page()
    at.button(key="deactivate_u-2").click()
    at.run()
    at.button(key="cancel_deactivate_u-2").click()
    at.run()
    assert CONFIRM_KEY not in at.session_state
    assert service.deactivated == []


def test_another_action_drops_the_key(service: FakeService) -> None:
    at = _page()
    at.button(key="deactivate_u-2").click()
    at.run()
    at = _create(at)
    assert CONFIRM_KEY not in at.session_state
    assert service.deactivated == []


@pytest.mark.parametrize("stale_id", ["u-missing", "u-1", "u-3"])
def test_stale_own_or_inactive_id_drops_the_key(service: FakeService, stale_id: str) -> None:
    at = AppTest.from_file(PAGE)
    at.session_state["user"] = {"role": "admin", "id": "u-1"}
    at.session_state[CONFIRM_KEY] = ("deactivate", stale_id, "")
    at = at.run()
    assert CONFIRM_KEY not in at.session_state
    assert service.deactivated == []


def test_deactivate_on_another_row_replaces_the_pending_confirm(service: FakeService) -> None:
    """QA-011: only the second row shows a panel and Confirm hits that row."""
    service.users.append(_record("u-4", "ann@x.com"))
    at = _page()
    at.button(key="deactivate_u-2").click()
    at.run()
    at.button(key="deactivate_u-4").click()
    at.run()
    assert "Deactivate ann@x.com?" in _texts(at)
    assert "Deactivate bob@x.com?" not in _texts(at)
    _confirm(at, "deactivate", "u-4")
    assert service.deactivated == ["u-4"]


def test_double_confirm_on_inactive_user_shows_success(service: FakeService) -> None:
    """QA-014: the second run finds the user already inactive (service returns False)."""
    service.deactivate_user = lambda user_id, *, admin_password: (
        service.deactivated.append(user_id) or False
    )  # type: ignore[method-assign]
    at = _deactivate(_page(), "u-2")
    assert not at.exception
    assert len(at.error) == 0
    assert len(at.success) == 1
    assert service.deactivated == ["u-2"]


def test_list_error_drops_the_key(service: FakeService) -> None:
    service.list_error = RuntimeError("x")
    at = AppTest.from_file(PAGE)
    at.session_state["user"] = {"role": "admin", "id": "u-1"}
    at.session_state[CONFIRM_KEY] = ("deactivate", "u-2", "")
    at = at.run()
    assert CONFIRM_KEY not in at.session_state


# --- activate and role change ---------------------------------------------------


def _with_users(service: FakeService) -> None:
    service.users.append(_record("u-4", "ann@x.com", "admin"))


def _buttons(at: AppTest) -> dict[str, str]:
    return {str(b.key): b.label for b in at.button}


def test_buttons_per_row_state(service: FakeService) -> None:
    at = _page()
    keys = _buttons(at)
    assert "activate_u-3" in keys
    assert "deactivate_u-2" in keys
    assert "setrole_u-2_admin" in keys
    assert not {"activate_u-1", "deactivate_u-1", "setrole_u-1_admin"} & set(keys)
    assert "you" in _texts(at)


def test_role_button_label(service: FakeService) -> None:
    _with_users(service)
    keys = _buttons(_page())
    assert keys["setrole_u-2_admin"] == "Make admin"
    assert keys["setrole_u-4_user"] == "Make user"


def test_role_button_key_carries_the_new_role(service: FakeService) -> None:
    _with_users(service)
    keys = _buttons(_page())
    assert "setrole_u-2" not in keys
    assert {"setrole_u-2_admin", "setrole_u-4_user"} <= set(keys)
    assert "setrole_u-2_user" not in keys


def test_activate_replaces_a_pending_action(service: FakeService) -> None:
    at = AppTest.from_file(PAGE)
    at.session_state["user"] = {"role": "admin", "id": "u-1"}
    at.session_state[CONFIRM_KEY] = ("deactivate", "u-2", "")
    at = at.run()
    at.button(key="activate_u-3").click()
    at = at.run()
    assert "Activate gone@x.com?" in _texts(at)
    assert service.activated == []
    at = _confirm(at, "activate", "u-3")
    assert service.activated == ["u-3"]
    assert CONFIRM_KEY not in at.session_state
    assert not any(k.startswith("confirm_") for k in _buttons(at))


def test_activate_calls_service_once(service: FakeService) -> None:
    at = _page()
    at.button(key="activate_u-3").click()
    at = at.run()
    assert "Activate gone@x.com?" in _texts(at)
    assert service.activated == []
    at = _confirm(at, "activate", "u-3")
    assert service.activated == ["u-3"]
    assert len(at.success) == 1


def test_role_change_needs_confirm(service: FakeService) -> None:
    at = _page()
    at.button(key="setrole_u-2_admin").click()
    at = at.run()
    assert at.session_state[CONFIRM_KEY] == ("set_role", "u-2", "admin")
    assert "Make bob@x.com an admin?" in _texts(at)
    assert service.role_calls == []
    at = _confirm(at, "set_role", "u-2")
    assert service.role_calls == [("u-2", "admin")]
    assert CONFIRM_KEY not in at.session_state


def test_make_user_panel_text(service: FakeService) -> None:
    _with_users(service)
    at = _page()
    at.button(key="setrole_u-4_user").click()
    at = at.run()
    assert "Make ann@x.com a user?" in _texts(at)


def test_pending_role_already_applied_is_dropped(service: FakeService) -> None:
    at = AppTest.from_file(PAGE)
    at.session_state["user"] = {"role": "admin", "id": "u-1"}
    at.session_state[CONFIRM_KEY] = ("set_role", "u-2", "user")
    at = at.run()
    assert CONFIRM_KEY not in at.session_state
    assert not any(k.startswith("confirm_") for k in _buttons(at))
    assert service.role_calls == []


def test_cancel_drops_a_role_change(service: FakeService) -> None:
    at = _page()
    at.button(key="setrole_u-2_admin").click()
    at = at.run()
    at.button(key="cancel_set_role_u-2").click()
    at = at.run()
    assert CONFIRM_KEY not in at.session_state
    assert service.role_calls == []


@pytest.mark.parametrize("target", ["u-missing", "u-3", "u-1", "u-2"])
def test_stale_pending_role_change(service: FakeService, target: str) -> None:
    at = AppTest.from_file(PAGE)
    at.session_state["user"] = {"role": "admin", "id": "u-1"}
    at.session_state[CONFIRM_KEY] = ("set_role", target, "admin" if target == "u-1" else "user")
    at = at.run()
    assert CONFIRM_KEY not in at.session_state
    assert service.role_calls == []


def test_role_change_error_message(service: FakeService) -> None:
    service.set_role_error = SelfRoleChangeError("u-2")
    at = _page()
    at.button(key="setrole_u-2_admin").click()
    at = at.run()
    at = _confirm(at, "set_role", "u-2")
    assert [e.value for e in at.error] == ["You cannot change your own role."]


def test_columns_match() -> None:
    """The module renders the page on import, so read the constants from the source."""
    tree = ast.parse(Path(PAGE).read_text())
    lengths = {
        t.id: len(ast.literal_eval(node.value))
        for node in tree.body
        if isinstance(node, ast.Assign)
        for t in node.targets
        if isinstance(t, ast.Name) and t.id in {"_COLUMNS", "_WIDTHS"}
    }
    assert lengths["_COLUMNS"] == lengths["_WIDTHS"]


# --- registration in app.py -----------------------------------------------------


@contextmanager
def _app(role: str) -> Iterator[AppTest]:
    """Run app.py with no settings and ``current_user`` returning a *role* principal."""
    at = AppTest.from_file(APP)
    user = {"id": "u-1", "tenant_id": "t-1", "email": "a@x.com", "role": role}
    with (
        patch("config.settings.get_settings", MagicMock()),
        patch("ui.components.auth.CookieModel", MagicMock()),
        patch("ui.components.auth.current_user", lambda cookie: user),
        patch("ui.components.auth.set_current_tenant"),
        patch("ui.components.health_status._cached_health", lambda: {"status": "ok"}),
        patch("ui.components.health_status._cached_model_health", lambda: {"status": "ok"}),
    ):
        yield at.run()


def test_admin_has_users_page(service: FakeService) -> None:
    with _app("admin") as at:
        assert not at.exception
        at._page_hash = calc_hash("users")
        at.run()
        assert not at.exception
        assert any(b.label == "Create user" for b in at.button)


def test_user_has_no_users_page(service: FakeService) -> None:
    pages: list[Any] = []
    real = st.navigation

    def spy(items: list[Any], **kwargs: Any) -> Any:
        pages.extend(items)
        return real(items, **kwargs)

    with patch("streamlit.navigation", spy), _app("user") as at:
        assert not at.exception
    assert [p.title for p in pages if p.visibility == "visible"] == [
        "Home",
        "Search",
        "Procedures",
        "Ask",
        "Law on a date",
        "Documents",
        "Changes",
        "Account",
    ]
    assert service.repos == []


def test_confirm_role_change_shows_new_role_in_same_rerun(service: FakeService) -> None:
    def apply(user_id: str, role: str, *, admin_password: str) -> bool:
        service.role_calls.append((user_id, role))
        for user in service.users:
            if user["id"] == user_id:
                user["role"] = role
        return True

    service.set_role = apply  # type: ignore[method-assign]
    at = _page()
    at.button(key="setrole_u-2_admin").click()
    at = at.run()
    at = _confirm(at, "set_role", "u-2")
    assert service.role_calls == [("u-2", "admin")]
    assert "bob@x.com" in _texts(at)
    row = _texts(at)[_texts(at).index("bob@x.com") :][:3]
    assert row[2] == "admin"
    assert at.button(key="setrole_u-2_user").label == "Make user"


# --- reset password -------------------------------------------------------------

NEW_PW = "brand-new-password-9"
SHORT_PW = "x" * (MIN_PASSWORD_CHARS - 1)
RESET_MESSAGES = {
    "own": "You cannot reset your own password here.",
    "throttle": "Too many password resets in a short time. Try again later.",
    "rule": "The new password does not meet the rules.",
    "redis": "Password reset unavailable. Try again later.",
}


def _open_reset(at: AppTest, user_id: str = "u-2") -> AppTest:
    at.button(key=f"reset_password_{user_id}").click()
    return at.run()


def _confirm_reset(at: AppTest, password: str = NEW_PW, user_id: str = "u-2") -> AppTest:
    at.text_input(key=RESET_KEY).input(password)
    return _confirm(at, "reset_password", user_id)


def _reset(service: FakeService, password: str = NEW_PW) -> AppTest:
    return _confirm_reset(_open_reset(_page()), password)


def _state_values(at: AppTest) -> list[Any]:
    return [at.session_state[k] for k in at.session_state]


def _assert_cleared(at: AppTest, password: str = NEW_PW) -> None:
    assert at.session_state[RESET_KEY] == ""
    assert at.session_state[PANEL_OWN_KEY] == ""
    for secret in (password, OWN_PW):
        assert secret not in _state_values(at)
        assert secret not in _all_text(at)


def test_row_layout_own_row(service: FakeService) -> None:
    at = _page()
    assert "you" in _texts(at)
    keys = _buttons(at)
    assert not {k for k in keys if k.endswith("_u-1") or "_u-1_" in k}


def test_row_layout_active_other(service: FakeService) -> None:
    keys = _buttons(_page())
    assert keys["deactivate_u-2"] == "Deactivate"
    assert keys["setrole_u-2_admin"] == "Make admin"
    assert keys["reset_password_u-2"] == "Reset password"  # noqa: S105 (button label)


def test_row_layout_inactive_other(service: FakeService) -> None:
    keys = _buttons(_page())
    assert keys["activate_u-3"] == "Activate"
    assert keys["reset_password_u-3"] == "Reset password"  # noqa: S105 (button label)
    assert not {k for k in keys if k.endswith("u-3") or "_u-3_" in k} - {
        "activate_u-3",
        "reset_password_u-3",
        "erase_data_u-3",
    }


def test_click_opens_form(service: FakeService) -> None:
    at = _open_reset(_page())
    assert at.session_state[CONFIRM_KEY] == ("reset_password", "u-2", "")
    assert "Set a new password for bob@x.com." in _texts(at)
    assert at.text_input(key=RESET_KEY).label == "New password"
    assert at.text_input(key=RESET_KEY).proto.type == TextInputProto.PASSWORD
    assert at.button(key="confirm_reset_password_u-2").label == "Confirm"
    assert at.button(key="cancel_reset_password_u-2").label == "Cancel"
    assert service.resets == []


def test_reset_form_opens_on_inactive_row(service: FakeService) -> None:
    at = _open_reset(_page(), "u-3")
    assert at.session_state[CONFIRM_KEY] == ("reset_password", "u-3", "")
    assert "Set a new password for gone@x.com." in _texts(at)
    assert at.button(key="confirm_reset_password_u-3").label == "Confirm"


def test_confirm_resets_once_and_clears(
    service: FakeService, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("INFO")
    at = _reset(service)
    assert NEW_PW not in caplog.text
    assert not at.exception
    assert service.resets == [("u-2", NEW_PW)]
    assert [s.value for s in at.success] == [RESET_DONE]
    assert CONFIRM_KEY not in at.session_state
    _assert_cleared(at)


def test_cancel_changes_nothing(service: FakeService) -> None:
    at = _open_reset(_page())
    at.text_input(key=RESET_KEY).input(NEW_PW)
    at.button(key="cancel_reset_password_u-2").click()
    at = at.run()
    assert service.resets == []
    assert CONFIRM_KEY not in at.session_state
    _assert_cleared(at)


def test_rerun_after_success_does_not_repeat_reset(service: FakeService) -> None:
    """QA-048: a rerun without a click leaves the one reset as it was."""
    at = _reset(service)
    assert service.resets == [("u-2", NEW_PW)]

    at = at.run()

    assert not at.exception
    assert service.resets == [("u-2", NEW_PW)]


def test_empty_password_refused_by_rule(service: FakeService) -> None:
    """QA-049: an empty field shows the rule text, calls nothing, and stays empty."""
    at = _reset(service, "")
    assert service.resets == []
    assert [e.value for e in at.error] == [f"- {PASSWORD_RULE}"]
    assert at.session_state[CONFIRM_KEY] == ("reset_password", "u-2", "")
    assert at.text_input(key=RESET_KEY).value == ""


def test_cred_cleared_after_success(service: FakeService) -> None:
    _assert_cleared(_reset(service))


def test_cred_cleared_after_rule_refusal(service: FakeService) -> None:
    _assert_cleared(_reset(service, SHORT_PW), SHORT_PW)


def test_cred_cleared_after_throttle_refusal(service: FakeService) -> None:
    service.reset_error = UserCreateThrottledError("limit")
    _assert_cleared(_reset(service))


def test_cred_cleared_after_not_found(service: FakeService) -> None:
    service.reset_error = UserNotFoundError("u-2")
    _assert_cleared(_reset(service))


def test_rule_refusal_keeps_form_open(service: FakeService) -> None:
    at = _reset(service, SHORT_PW)
    assert service.resets == []
    assert [e.value for e in at.error] == [f"- {PASSWORD_RULE}"]
    assert at.session_state[CONFIRM_KEY] == ("reset_password", "u-2", "")
    field_ = at.text_input(key=RESET_KEY)
    assert field_.label == "New password"
    assert field_.value == ""


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (SelfPasswordResetError("u-2"), RESET_MESSAGES["own"]),
        (UserCreateThrottledError("limit"), RESET_MESSAGES["throttle"]),
        (UserCreateRefusedError("rule"), RESET_MESSAGES["rule"]),
        (RedisConnectionError("valkey down"), RESET_MESSAGES["redis"]),
        (UserNotFoundError("u-2"), "User not found."),
        (PrincipalRequiredError("no admin"), ADMIN_REQUIRED),
        (RuntimeError(f"bug {HASH}"), DB_ERROR),
    ],
)
def test_messages_per_error(service: FakeService, error: Exception, message: str) -> None:
    service.reset_error = error
    at = _reset(service)
    assert [e.value for e in at.error] == [message]
    text = _all_text(at)
    assert NEW_PW not in text
    assert HASH not in text


def test_redis_subclass_reset_vs_create(service: FakeService) -> None:
    service.reset_error = RedisConnectionError("x")
    service.create_error = RedisConnectionError("x")
    assert [e.value for e in _reset(service).error] == [RESET_MESSAGES["redis"]]
    create = _create(_page())
    assert [e.value for e in create.error] == ["User creation unavailable. Try again later."]


def test_per_action_map_wins(service: FakeService) -> None:
    service.reset_error = UserCreateRefusedError("rule")
    service.create_error = UserCreateRefusedError("dup")
    assert [e.value for e in _reset(service).error] == [RESET_MESSAGES["rule"]]
    assert [e.value for e in _create(_page()).error] == ["Cannot create this user."]


def test_redis_log_names_action(service: FakeService, caplog: pytest.LogCaptureFixture) -> None:
    service.reset_error = RedisConnectionError("x")
    service.create_error = RedisConnectionError("x")
    _reset(service)
    _create(_page())
    logged = [r.getMessage() for r in caplog.records]
    assert "user reset throttle unavailable: ConnectionError" in logged
    assert "user create throttle unavailable: ConnectionError" in logged
    assert NEW_PW not in caplog.text


def test_rule_refusal_logs_reset_label(
    service: FakeService, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("INFO")
    _reset(service, SHORT_PW)
    logged = " ".join(r.getMessage() for r in caplog.records)
    assert "user reset refused by page check: 1 problems" in logged
    assert SHORT_PW not in logged


@pytest.mark.parametrize(
    ("target", "kept"), [("u-3", True), ("u-2", True), ("u-missing", False), ("u-1", False)]
)
def test_stale_pending_reset(service: FakeService, target: str, kept: bool) -> None:
    at = AppTest.from_file(PAGE)
    at.session_state["user"] = {"role": "admin", "id": "u-1"}
    at.session_state[CONFIRM_KEY] = ("reset_password", target, "")
    at = at.run()
    assert (CONFIRM_KEY in at.session_state) is kept
    assert not at.error
    assert not at.success
    assert service.resets == []


# --- erase stored data ----------------------------------------------------------


@pytest.mark.parametrize(("user_id", "email"), [("u-2", "bob@x.com"), ("u-3", "gone@x.com")])
def test_erase_data_needs_confirm_and_runs_once(
    service: FakeService, user_id: str, email: str
) -> None:
    at = _page()
    at.button(key=f"erase_data_{user_id}").click()
    at = at.run()
    question = f"Erase all questions, answers and ticked steps of {email}? You cannot undo this."
    assert question in _texts(at)
    assert service.erased == []
    at = _confirm(at, "erase_data", user_id)
    assert service.erased == [user_id]
    assert service.role_calls == []
    assert len(service.own_passwords) == 1
    assert [s.value for s in at.success] == ["Stored data erased."]
    assert at.run().session_state["user"]["id"] == "u-1"
    assert service.erased == [user_id]


def test_erase_data_cancel_changes_nothing(service: FakeService) -> None:
    at = _page()
    at.button(key="erase_data_u-2").click()
    at.run()
    at.button(key="cancel_erase_data_u-2").click()
    at = at.run()
    assert service.erased == []
    assert CONFIRM_KEY not in at.session_state


def test_erase_data_error_shows_the_fixed_text(service: FakeService) -> None:
    service.erase_error = UserNotFoundError("secret")
    at = _page()
    at.button(key="erase_data_u-2").click()
    at.run()
    at = _confirm(at, "erase_data", "u-2")
    assert [e.value for e in at.error] == ["User not found."]


def test_erase_data_without_the_own_password_calls_nothing(service: FakeService) -> None:
    at = _page()
    at.button(key="erase_data_u-2").click()
    at.run()
    at.button(key="confirm_erase_data_u-2").click()
    at = at.run()
    assert service.erased == []
    assert "your own password is required" in str(at.error[0].value)


# --- step-up: the acting admin's own password -------------------------------------

STEP_UP_WRONG = "Your password is wrong. Nothing was changed."
STEP_UP_THROTTLED = "Too many password attempts. Nothing was changed. Try again later."
ACTION_DOWN = "This action is unavailable. Nothing was changed. Try again later."
# action -> (button that opens the panel, target, name of the error field of the fake)
PANELS = {
    "deactivate": ("deactivate_u-2", "u-2", "deactivate_error"),
    "activate": ("activate_u-3", "u-3", "activate_error"),
    "set_role": ("setrole_u-2_admin", "u-2", "set_role_error"),
    "reset_password": ("reset_password_u-2", "u-2", "reset_error"),
}


def _act(at: AppTest, action: str, own: str = OWN_PW) -> AppTest:
    button, target, _ = PANELS[action]
    at.button(key=button).click()
    at = at.run()
    if action == "reset_password":
        at.text_input(key=RESET_KEY).input(NEW_PW)
    return _confirm(at, action, target, own)


@pytest.mark.parametrize("action", sorted(PANELS))
def test_every_row_action_sends_the_own_password(service: FakeService, action: str) -> None:
    at = _act(_page(), action)
    assert len(at.success) == 1
    assert service.own_passwords == [OWN_PW]
    assert OWN_PW not in _state_values(at)


def test_create_sends_the_own_password_and_clears_it(service: FakeService) -> None:
    at = _create(_page())
    assert service.own_passwords == [OWN_PW]
    assert at.text_input(key=CREATE_OWN_KEY).value == ""
    assert OWN_PW not in _state_values(at)


@pytest.mark.parametrize("action", sorted(PANELS))
def test_empty_own_password_makes_no_service_call(service: FakeService, action: str) -> None:
    at = _act(_page(), action, own="")
    assert service.own_passwords == []
    assert [e.value for e in at.error] == [f"- {OWN_RULE}"]
    assert CONFIRM_KEY in at.session_state


def test_create_without_own_password_makes_no_service_call(service: FakeService) -> None:
    at = _fill(_page())
    at.text_input(key=CREATE_OWN_KEY).input("")
    at = at.run()
    assert service.own_passwords == []
    assert [e.value for e in at.error] == [f"- {OWN_RULE}"]


@pytest.mark.parametrize("action", sorted(PANELS))
def test_wrong_own_password_keeps_the_panel_open(service: FakeService, action: str) -> None:
    setattr(service, PANELS[action][2], StepUpFailedError("raw"))
    at = _act(_page(), action)
    assert [e.value for e in at.error] == [STEP_UP_WRONG]
    assert at.session_state[CONFIRM_KEY][0] == action
    assert at.text_input(key=PANEL_OWN_KEY).value == ""
    assert OWN_PW not in _state_values(at)


@pytest.mark.parametrize("action", sorted(PANELS))
def test_step_up_limit_closes_the_panel(service: FakeService, action: str) -> None:
    setattr(service, PANELS[action][2], StepUpThrottledError("raw"))
    at = _act(_page(), action)
    assert [e.value for e in at.error] == [STEP_UP_THROTTLED]
    assert CONFIRM_KEY not in at.session_state


@pytest.mark.parametrize("action", ["activate", "deactivate", "set_role"])
def test_redis_error_shows_the_action_text(
    service: FakeService, action: str, caplog: pytest.LogCaptureFixture
) -> None:
    setattr(service, PANELS[action][2], RedisConnectionError("valkey down"))
    at = _act(_page(), action)
    assert [e.value for e in at.error] == [ACTION_DOWN]
    logged = [r.getMessage() for r in caplog.records]
    assert f"user {action} throttle unavailable: ConnectionError" in logged


def test_wrong_own_password_on_create_keeps_the_form(service: FakeService) -> None:
    service.create_error = StepUpFailedError("raw")
    at = _create(_page())
    assert [e.value for e in at.error] == [STEP_UP_WRONG]
    assert at.text_input(key="new_user_email").value == "new@x.com"
    assert at.text_input(key=CREATE_OWN_KEY).value == ""


def test_own_password_fields_are_password_inputs(service: FakeService) -> None:
    at = _page()
    at.button(key="deactivate_u-2").click()
    at = at.run()
    for key in (CREATE_OWN_KEY, PANEL_OWN_KEY):
        proto = at.text_input(key=key).proto
        assert proto.type == TextInputProto.PASSWORD
        assert proto.autocomplete == "current-password"


@pytest.mark.parametrize("target", ["u-missing", "u-1", "u-2"])
def test_stale_pending_activate_is_dropped(service: FakeService, target: str) -> None:
    """Gone, own, or already active."""
    at = AppTest.from_file(PAGE)
    at.session_state["user"] = {"role": "admin", "id": "u-1"}
    at.session_state[CONFIRM_KEY] = ("activate", target, "")
    at = at.run()
    assert CONFIRM_KEY not in at.session_state
    assert service.activated == []


def test_wrong_own_password_is_said_below_its_field(service: FakeService) -> None:
    service.create_error = StepUpFailedError()
    at = _create(_page())

    order = [getattr(n, "label", getattr(n, "value", None)) for n in at.main]
    wrong = "Your password is wrong. Nothing was changed."
    assert order[order.index(wrong) - 1] == "Your password"

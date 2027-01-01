"""The Account page: form checks, fixed messages and the renewed session."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from redis.exceptions import RedisError
from streamlit.testing.v1 import AppTest

from config.settings import get_settings
from core.security import PrincipalRequiredError
from core.users import StepUpFailedError, StepUpThrottledError

PAGE = str(Path(__file__).resolve().parents[3] / "src" / "ui" / "views" / "account.py")
USER = {"id": "u1", "tenant_id": "t1", "email": "me@x.pl", "name": "", "role": "user"}
CURRENT = "current-password-1"
NEW = "brand-new-password-2"


@pytest.fixture
def change() -> Iterator[Any]:
    with (
        patch("core.users.change_own_password", return_value=4) as fake,
        patch("ui.components.auth.get_store"),
        patch("ui.components.auth.get_redis"),
    ):
        yield fake


def _submit(current: str = CURRENT, new: str = NEW, again: str = NEW) -> AppTest:
    at = AppTest.from_file(PAGE, default_timeout=10)
    at.session_state["user"] = dict(USER)
    at.run()
    for field, value in zip(at.text_input, (current, new, again), strict=True):
        field.input(value)
    return at.button[0].click().run()


def test_change_renews_the_session(change: Any) -> None:
    at = _submit()
    assert not at.exception
    assert at.session_state["username"] == "me@x.pl|4"
    assert at.session_state["auth_cookie_pending"] == "set"
    assert [s.value for s in at.success] == [
        "Password changed. Your other sessions are signed out."
    ]
    assert change.call_args.kwargs == {"current": CURRENT, "new": NEW}
    limiter = change.call_args.args[1]
    settings = get_settings()
    assert (limiter._prefix, limiter._max, limiter._window) == (
        "user:stepup:",
        settings.login_max_failures,
        settings.login_window_seconds,
    )


@pytest.mark.parametrize(
    ("fields", "reason"),
    [
        ({"current": ""}, "Enter your current password."),
        ({"again": "another-password-3"}, "The two new passwords differ."),
        ({"new": CURRENT, "again": CURRENT}, "The new password must differ from the current one."),
        ({"new": "short", "again": "short"}, "Password needs 12 to 72 characters"),
    ],
)
def test_form_problems_do_not_reach_the_service(
    change: Any, fields: dict[str, str], reason: str
) -> None:
    at = _submit(**fields)
    assert reason in at.error[0].value
    assert change.call_count == 0


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (StepUpFailedError(), "Your current password is wrong."),
        (StepUpThrottledError(), "Too many password attempts."),
        (PrincipalRequiredError(), "Nothing was changed. Sign in again."),
        (RedisError(), "Password change unavailable."),
        (RuntimeError("secret detail"), "Database error."),
    ],
)
def test_failures_show_a_fixed_message(change: Any, error: Exception, message: str) -> None:
    change.side_effect = error
    at = _submit()
    assert at.error[0].value.startswith(message)
    assert "secret detail" not in at.error[0].value
    assert "username" not in at.session_state


def _values(at: AppTest) -> list[str]:
    return [str(field.value) for field in at.text_input]


def test_each_problem_has_its_own_message(change: Any) -> None:
    at = _submit(current="", new="short", again="other")
    messages = [e.value for e in at.error]
    assert messages == [
        "Enter your current password.",
        "Password needs 12 to 72 characters (fewer fit with letters such as ą or ї).",
        "The two new passwords differ.",
    ]
    assert not any(".;" in m or "bytes" in m for m in messages)


def test_typed_passwords_stay_after_an_error(change: Any) -> None:
    at = _submit(again="another-password-3")
    assert _values(at) == [CURRENT, NEW, "another-password-3"]
    change.side_effect = StepUpFailedError()
    at = _submit()
    assert _values(at) == [CURRENT, NEW, NEW]


def test_fields_are_empty_after_a_change(change: Any) -> None:
    at = _submit()
    at.run()
    assert _values(at) == ["", "", ""]


def test_banner_is_not_shown_to_another_user(change: Any) -> None:
    at = _submit()
    at.session_state["user"] = dict(USER, id="u2")
    at.run()
    assert not at.success


def test_without_a_user_there_is_no_form(change: Any) -> None:
    at = AppTest.from_file(PAGE, default_timeout=10).run()
    assert not at.exception
    assert not at.text_input

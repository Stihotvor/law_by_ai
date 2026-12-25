"""Login form: success, generic failure, database errors and the role source."""

from __future__ import annotations

import logging
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, patch

import jwt
import pytest
from auth_page_driver import auth_script, login_form_shown, markdown_text, open_page, submit_login
from factories.auth import COOKIE, KEY, LoginEnv, make_token
from sqlalchemy.exc import OperationalError, ProgrammingError, SQLAlchemyError
from streamlit.testing.v1 import AppTest

from ui.components import auth

FAILED = "Invalid email or password."


def test_admin_logs_in(login_env: LoginEnv) -> None:
    at = submit_login(open_page(), "Admin@X.com")
    assert "hello admin same=True" in markdown_text(at)
    assert at.session_state["username"] == "admin@x.com|3"
    assert (
        jwt.decode(login_env.jar[COOKIE], KEY, algorithms=["HS256"])["username"] == "admin@x.com|3"
    )
    login_env.set_tenant.assert_called_with("t-1")
    assert login_env.deleted == 0
    assert "auth_cookie_pending" not in at.session_state


@pytest.mark.parametrize("email", ["admin@x.com", "nobody@x.com"])
def test_wrong_password_or_unknown_email_shows_one_generic_error(
    login_env: LoginEnv, email: str
) -> None:
    at = submit_login(open_page(), email, "wrong")
    assert [e.value for e in at.error] == [FAILED]
    assert "user" not in at.session_state
    assert "username" not in at.session_state
    assert login_env.jar == {}
    assert "auth_cookie_pending" not in at.session_state
    assert login_form_shown(at)


@pytest.mark.parametrize(
    "error",
    [
        OperationalError("SELECT", {}, Exception("down")),
        ProgrammingError("SELECT", {}, Exception("bad")),
        SQLAlchemyError("other"),
    ],
)
def test_database_error_shows_login_unavailable(login_env: LoginEnv, error: Exception) -> None:
    at = open_page()
    login_env.store.error = error
    at = submit_login(at, "admin@x.com")
    assert [e.value for e in at.error] == ["Login unavailable. Try again later."]
    assert "user" not in at.session_state
    assert not at.exception


def test_database_down_on_rerun_shows_login_unavailable(login_env: LoginEnv) -> None:
    at = submit_login(open_page(), "admin@x.com")
    login_env.store.error = OperationalError("SELECT", {}, Exception("down"))
    at.run()
    assert [e.value for e in at.error] == ["Login unavailable. Try again later."]
    assert "hello" not in markdown_text(at)


def test_role_comes_only_from_database_row(login_env: LoginEnv) -> None:
    login_env.jar[COOKIE] = make_token("user@x.com|3", role="admin")
    at = AppTest.from_function(auth_script)
    at.query_params["role"] = "admin"
    at.run()
    assert "hello user" in markdown_text(at)
    assert at.session_state["user"]["role"] == "user"


def _submit(fake_st: MagicMock) -> list[list[Any]]:
    """Submit the login form; return the cookie calls and pending op seen at each rerun."""
    cookie = MagicMock()
    fake_st.form_submit_button.return_value = True
    seen: list[list[Any]] = []
    fake_st.rerun.side_effect = lambda: seen.append(
        [cookie.mock_calls, fake_st.session_state.get("auth_cookie_pending")]
    )
    settings = SimpleNamespace(auth_cookie_expiry_days=1)
    row = {
        "id": "u-1",
        "tenant_id": "t-1",
        "email": "a@x.com",
        "name": "A",
        "role": "admin",
        "session_version": 3,
    }
    with (
        patch.object(auth, "get_settings", lambda: settings),
        patch.object(auth, "_attempt", lambda email, password: row),
    ):
        auth.login_form(cookie)
    return seen


def test_login_run_defers_the_cookie_write(fake_st: MagicMock) -> None:
    seen = _submit(fake_st)
    assert seen == [[[], "set"]]
    assert fake_st.session_state["auth_cookie_pending"] == "set"


def test_next_run_writes_the_cookie_once_without_a_rerun(fake_st: MagicMock) -> None:
    fake_st.session_state["auth_cookie_pending"] = "set"
    cookie = MagicMock()
    user = {"id": "u-1", "tenant_id": "t-1", "email": "a@x.com", "name": "A", "role": "admin"}
    with (
        patch.object(auth, "get_settings", MagicMock()),
        patch.object(auth, "CookieModel", lambda *a: cookie),
        patch.object(auth, "_session_user", lambda c: user),
        patch.object(auth, "logout_button"),
    ):
        assert auth.require_auth() == user
    cookie.set_cookie.assert_called_once_with()
    cookie.delete_cookie.assert_not_called()
    assert "auth_cookie_pending" not in fake_st.session_state
    fake_st.rerun.assert_not_called()
    fake_st.switch_page.assert_not_called()


def test_qa_022_repeated_submit_writes_the_cookie_once(fake_st: MagicMock) -> None:
    first = _submit(fake_st)
    second = _submit(fake_st)
    assert first == [[[], "set"]]
    assert second == [[[], "set"]]
    fake_st.session_state["auth_cookie_pending"] = "set"
    cookie = MagicMock()
    user = {"id": "u-1", "tenant_id": "t-1", "email": "a@x.com", "name": "A", "role": "admin"}
    with (
        patch.object(auth, "get_settings", MagicMock()),
        patch.object(auth, "CookieModel", lambda *a: cookie),
        patch.object(auth, "_session_user", lambda c: user),
        patch.object(auth, "logout_button"),
    ):
        assert auth.require_auth() == user
    cookie.set_cookie.assert_called_once_with()
    fake_st.rerun.assert_called()  # only the two login runs rerun
    assert fake_st.rerun.call_count == 2


def test_failed_login_writes_no_cookie(fake_st: MagicMock) -> None:
    cookie = MagicMock()
    fake_st.form_submit_button.return_value = True
    with patch.object(auth, "_attempt", lambda email, password: None):
        auth.login_form(cookie)
    assert "auth_cookie_pending" not in fake_st.session_state
    assert cookie.mock_calls == []
    fake_st.rerun.assert_not_called()


def test_pending_cookie_op_log_holds_no_secret(
    fake_st: MagicMock, caplog: pytest.LogCaptureFixture
) -> None:
    fake_st.session_state["auth_cookie_pending"] = "set"
    fake_st.session_state["username"] = "secret@x.com|3"
    cookie = MagicMock()
    with caplog.at_level(logging.DEBUG, logger=auth.__name__):
        assert auth._run_pending_cookie_op(cookie, "set") == "set"
    records = [r for r in caplog.records if "auth_cookie_op" in r.getMessage()]
    assert [r.getMessage() for r in records] == ["auth_cookie_op op=set"]
    assert "secret@x.com" not in caplog.text
    assert "@" not in caplog.text

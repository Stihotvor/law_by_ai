"""Logout: session, tenant and cookie cleanup, and replay of copied cookies."""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, patch

import pytest
import streamlit as st
from auth_page_driver import login_form_shown, markdown_text, open_page, submit_login
from factories.auth import COOKIE, FakeCookie, LoginEnv, Stopped, make_token
from sqlalchemy.exc import OperationalError

from ui.components import auth

LOGOUT_WARNING = (
    "You are logged out here, but the server could not revoke other copies of your session. "
    "They stay valid until the cookie expires."
)


def test_logout_clears_session_tenant_and_cookie(login_env: LoginEnv) -> None:
    at = submit_login(open_page(), "admin@x.com")
    at.button(key="logout_button").click()
    at.run()
    assert "user" not in at.session_state
    assert "username" not in at.session_state
    assert auth.current_role() == ""
    login_env.reset_tenant.assert_called()
    assert login_env.jar == {}
    assert login_form_shown(at)


def test_logout_bumps_session_version_before_cookie_delete(login_env: LoginEnv) -> None:
    at = submit_login(open_page(), "admin@x.com")
    deleted = login_env.deleted
    at.button(key="logout_button").click()
    at.run()
    assert login_env.store.bumped == [("u-1", deleted)]
    assert login_env.deleted == deleted + 1


def test_logout_clears_locally_and_warns_when_bump_fails(login_env: LoginEnv) -> None:
    at = submit_login(open_page(), "admin@x.com")
    deleted = login_env.deleted
    login_env.store.bump_error = OperationalError("UPDATE", {}, Exception("down"))
    at.button(key="logout_button").click()
    at.run()
    assert "user" not in at.session_state
    assert "username" not in at.session_state
    assert auth.EXPIRES_KEY not in at.session_state
    login_env.reset_tenant.assert_called()
    assert login_env.jar == {}
    assert login_env.deleted == deleted + 1
    assert login_form_shown(at)
    assert [w.value for w in at.warning] == [LOGOUT_WARNING]
    assert auth.LOGOUT_WARNING_KEY not in at.session_state
    at.run()
    assert len(at.warning) == 0


def test_copied_cookie_replayed_in_new_session_after_logout_is_refused(login_env: LoginEnv) -> None:
    at = submit_login(open_page(), "admin@x.com")
    token = login_env.jar[COOKIE]
    at.button(key="logout_button").click()
    at.run()
    assert login_env.store.rows["admin@x.com"]["session_version"] == 4
    login_env.jar[COOKIE] = token
    fresh = open_page()
    assert login_form_shown(fresh)
    assert "user" not in fresh.session_state


def test_stale_browser_cookie_does_not_log_in_after_logout(login_env: LoginEnv) -> None:
    at = submit_login(open_page(), "admin@x.com")
    token = login_env.jar[COOKIE]
    at.button(key="logout_button").click()
    at.run()
    login_env.jar[COOKIE] = token  # the browser still sends the old cookie
    at.run()
    assert login_form_shown(at)
    assert "user" not in at.session_state


def test_login_after_logout_does_not_delete_new_cookie(login_env: LoginEnv) -> None:
    at = submit_login(open_page(), "admin@x.com")
    at.button(key="logout_button").click()
    at.run()
    deleted = login_env.deleted
    login_env.jar[COOKIE] = make_token("admin@x.com|3")  # stale copy still sent
    at = submit_login(at, "admin@x.com")
    assert "hello admin" in markdown_text(at)
    assert login_env.deleted == deleted


def test_logout_run_defers_the_cookie_delete(fake_st: MagicMock) -> None:
    fake_st.session_state[auth.SESSION_USER_KEY] = {"id": "u-1"}
    fake_st.sidebar.button.return_value = True
    cookie = MagicMock()
    seen: list[Any] = []
    fake_st.rerun.side_effect = lambda: seen.append(
        (cookie.mock_calls, fake_st.session_state.get("auth_cookie_pending"))
    )
    with patch.object(auth, "_revoke", lambda user: True):
        auth.logout_button(cookie)
    assert seen == [([], "delete")]
    cookie.delete_cookie.assert_not_called()


def _require_signed_out(fake_st: MagicMock, cookie: MagicMock, sent: bool) -> None:
    login_form = MagicMock()
    with (
        patch.object(auth, "get_settings", MagicMock()),
        patch.object(auth, "CookieModel", lambda *a: cookie),
        patch.object(auth, "_session_user", lambda c: None),
        patch.object(auth, "_cookie_sent", lambda name: sent),
        patch.object(auth, "login_form", login_form),
        pytest.raises(Stopped),
    ):
        auth.require_auth()
    login_form.assert_called_once_with(cookie)


def test_next_run_after_logout_deletes_the_cookie_once(fake_st: MagicMock) -> None:
    fake_st.session_state.update({"auth_cookie_pending": "delete", auth.LOGOUT_KEY: True})
    cookie = MagicMock()
    _require_signed_out(fake_st, cookie, sent=False)
    cookie.delete_cookie.assert_called_once_with()
    assert "auth_cookie_pending" not in fake_st.session_state


def test_later_run_after_the_delete_does_not_delete_again(fake_st: MagicMock) -> None:
    fake_st.session_state.update({"auth_cookie_pending": "delete", auth.LOGOUT_KEY: True})
    cookie = MagicMock()
    _require_signed_out(fake_st, cookie, sent=False)
    _require_signed_out(fake_st, cookie, sent=True)  # stale cookie still sent
    cookie.delete_cookie.assert_called_once_with()


def test_login_after_logout_never_mixes_set_and_delete(login_env: LoginEnv) -> None:
    marks: list[int] = []
    real_rerun = st.rerun

    def rerun(*args: Any, **kwargs: Any) -> None:
        marks.append(len(FakeCookie.calls))
        real_rerun(*args, **kwargs)

    with patch.object(st, "rerun", rerun):
        at = submit_login(open_page(), "admin@x.com")
        marks.append(len(login_env.calls))
        at.button(key="logout_button").click()
        at.run()
        marks.append(len(login_env.calls))
        at = submit_login(at, "admin@x.com")
        marks.append(len(login_env.calls))
    runs = [login_env.calls[a:b] for a, b in zip([0, *marks], marks, strict=False)]
    assert all(not {"set", "delete"} <= set(run) for run in runs)
    assert login_env.calls == ["set", "delete", "set"]
    assert COOKIE in login_env.jar

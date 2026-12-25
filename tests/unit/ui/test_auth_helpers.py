"""T2 helpers: current_user, login_gate, enter_session, return-page keys, no-access view."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from auth_page_driver import login_form_shown, markdown_text, submit_login
from factories.auth import FakeCookie, LoginEnv
from streamlit.testing.v1 import AppTest

from ui.components import auth

KEY = auth.RETURN_PAGE_KEY
BLOCKED = auth.RETURN_BLOCKED_KEY


def _page(url_path: str) -> Any:
    return SimpleNamespace(url_path=url_path)


# --- AppTest scripts -------------------------------------------------------------


def _current_user_script() -> None:
    import streamlit as st

    from config.settings import get_settings
    from ui.components import auth

    s = get_settings()
    cookie = auth.CookieModel(s.auth_cookie_name, s.auth_cookie_key, s.auth_cookie_expiry_days)
    st.session_state["result"] = auth.current_user(cookie)
    st.markdown("continued")


def _login_gate_script() -> None:
    import streamlit as st

    from config.settings import get_settings
    from ui.components import auth

    s = get_settings()
    cookie = auth.CookieModel(s.auth_cookie_name, s.auth_cookie_key, s.auth_cookie_expiry_days)
    auth.login_gate(cookie, s.auth_cookie_name)
    st.markdown("after gate")


def _enter_script() -> None:
    import streamlit as st

    from config.settings import get_settings
    from core.security.principal import get_principal
    from ui.components import auth

    s = get_settings()
    cookie = auth.CookieModel(s.auth_cookie_name, s.auth_cookie_key, s.auth_cookie_expiry_days)
    user = {"id": "u-1", "tenant_id": "t-1", "email": "a@x.com", "name": "A", "role": "admin"}
    st.session_state.setdefault("auth_cookie_pending", "set")
    st.session_state["username"] = "a@x.com|3"
    auth.enter_session(user, cookie)
    st.markdown(f"principal={get_principal()}")


def _logout_script() -> None:
    from ui.components.auth import require_auth

    require_auth()


# --- current_user / login_gate / enter_session -----------------------------------


def test_current_user_does_not_stop_the_run(login_env: LoginEnv) -> None:
    at = AppTest.from_function(_current_user_script).run()
    assert not at.exception
    assert at.session_state["result"] is None
    assert markdown_text(at) == "continued"
    assert len(at.text_input) == 0
    assert len(at.button) == 0


def test_login_gate_stops_the_run(login_env: LoginEnv) -> None:
    at = AppTest.from_function(_login_gate_script).run()
    assert not at.exception
    assert login_form_shown(at)
    assert at.session_state[auth.LOGOUT_KEY] is False
    assert "after gate" not in markdown_text(at)


def test_enter_session_sets_context(login_env: LoginEnv) -> None:
    at = AppTest.from_function(_enter_script).run()
    assert not at.exception
    login_env.set_tenant.assert_called_with("t-1")
    assert "email='a@x.com'" in markdown_text(at)
    assert FakeCookie.calls == ["set"]
    assert at.button(key="logout_button")


# --- no-access view ---------------------------------------------------------------


def _admin_script() -> None:
    import streamlit as st

    from ui.components.auth import require_admin

    require_admin()
    st.markdown("admin content")


def test_require_admin_shows_no_access_and_home_link(home_link: MagicMock) -> None:
    at = AppTest.from_function(_admin_script)
    at.session_state["user"] = {"role": "user"}
    at.run()
    assert [w.value for w in at.warning] == ["You do not have access to this page."]
    home_link.assert_called_once_with("app.py", label="Home")
    assert "admin content" not in markdown_text(at)


def test_no_access_home_link_shows_with_empty_session_state(home_link: MagicMock) -> None:
    at = AppTest.from_function(_admin_script)
    at.session_state["user"] = {"role": "user"}
    at.run()
    assert not at.exception
    assert [w.value for w in at.warning] == ["You do not have access to this page."]
    home_link.assert_called_once_with("app.py", label="Home")


def test_role_missing_shows_no_access(home_link: MagicMock) -> None:
    at = AppTest.from_function(_admin_script)
    at.session_state["user"] = {"name": "x"}
    at.run()
    assert [w.value for w in at.warning] == ["You do not have access to this page."]
    home_link.assert_called_once()


# --- return key -------------------------------------------------------------------


def test_return_key_is_set_once(fake_st: MagicMock) -> None:
    auth.remember_target(_page("users"))
    auth.remember_target(_page("fetch"))
    assert fake_st.session_state[KEY] == "users"


def test_home_is_not_stored(fake_st: MagicMock) -> None:
    auth.remember_target(_page(""))
    assert KEY not in fake_st.session_state


def test_failed_login_keeps_the_key(login_env: LoginEnv) -> None:
    at = AppTest.from_function(_logout_script)
    at.session_state[KEY] = "users"
    at.run()
    at = submit_login(at, "admin@x.com", "wrong-password")
    assert at.session_state[KEY] == "users"
    at.run()
    assert at.session_state[KEY] == "users"


class _RunEnded(Exception):
    """What ``st.switch_page`` does to a run."""


@pytest.mark.parametrize(("target", "start"), [("users", 0), ("", 1)])
def test_lost_switch_is_repeated_until_the_page_runs(
    fake_st: MagicMock, target: str, start: int
) -> None:
    fake_st.session_state[KEY] = target
    pages = [_page(""), _page("users")]
    fake_st.switch_page.side_effect = _RunEnded
    for _ in range(2):
        with pytest.raises(_RunEnded):
            auth.follow_target(pages, pages[start])
    assert [c.args for c in fake_st.switch_page.call_args_list] == [(pages[1 - start],)] * 2

    auth.follow_target(pages, pages[1 - start])
    assert KEY not in fake_st.session_state
    auth.follow_target(pages, pages[start])
    assert fake_st.switch_page.call_count == 2


def test_unknown_target_is_ignored(fake_st: MagicMock) -> None:
    fake_st.session_state[KEY] = "gone"
    pages = [_page(""), _page("users")]
    auth.follow_target(pages, pages[0])
    fake_st.switch_page.assert_not_called()
    assert KEY not in fake_st.session_state


def test_logout_clears_the_key(login_env: LoginEnv) -> None:
    at = submit_login(AppTest.from_function(_logout_script).run(), "admin@x.com")
    at.session_state[KEY] = "users"
    at.button(key="logout_button").click()
    at.run()
    assert KEY not in at.session_state


def test_logout_stores_home_until_good_login(login_env: LoginEnv) -> None:
    at = submit_login(AppTest.from_function(_logout_script).run(), "admin@x.com")
    at.button(key="logout_button").click()
    at.run()
    assert at.session_state[BLOCKED] is True
    with patch.object(auth, "st", MagicMock(session_state=at.session_state)):
        auth.remember_target(_page("users"))
    assert at.session_state[KEY] == ""
    at = submit_login(at, "admin@x.com")
    assert BLOCKED not in at.session_state


def test_sign_out_delete_clears_key_but_stale_version_keeps_it(login_env: LoginEnv) -> None:
    at = AppTest.from_function(_logout_script)
    at.session_state[KEY] = "users"
    at.session_state[auth.COOKIE_PENDING_KEY] = "delete"
    at.run()
    assert KEY not in at.session_state
    at = AppTest.from_function(_logout_script)
    at.session_state[KEY] = "users"
    at.session_state[auth.USERNAME_KEY] = "admin@x.com|1"
    at.session_state[auth.EXPIRES_KEY] = 9_999_999_999.0
    at.run()
    assert at.session_state[KEY] == "users"

"""Navigation before login: page list by role, return to the asked page, no-access view."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
import streamlit as st
from auth_page_driver import login_form_shown, submit_login
from factories.auth import FakeCookie, LoginEnv
from streamlit.testing.v1 import AppTest
from streamlit.util import calc_hash

from core.users import UserPage
from ui.components import auth

APP = str(Path(__file__).resolve().parents[3] / "src" / "ui" / "app.py")
NO_ACCESS = "You do not have access to this page."
HOME = "Law by AI"
USER = {"id": "u-2", "tenant_id": "t-1", "email": "user@x.com", "name": "U", "role": "user"}
ADMIN = USER | {"id": "u-1", "email": "admin@x.com", "role": "admin"}


@dataclass
class Spy:
    """What the app passed to ``st.navigation`` and how often the Users body ran."""

    calls: list[tuple[list[Any], dict[str, Any]]] = field(default_factory=list)
    users_runs: int = 0
    layouts: list[str] = field(default_factory=list)

    def visible(self) -> list[str]:
        return [p.title for p in self.calls[-1][0] if p.visibility == "visible"]

    def hidden(self) -> list[str]:
        return [p.title for p in self.calls[-1][0] if p.visibility == "hidden"]


@pytest.fixture
def spy(login_env: LoginEnv) -> Iterator[Spy]:
    spy = Spy()
    real_nav = st.navigation
    real_admin = auth.require_admin
    real_config = st.set_page_config

    def navigation(pages: list[Any], **kwargs: Any) -> Any:
        spy.calls.append((pages, kwargs))
        return real_nav(pages, **kwargs)

    def set_page_config(**kwargs: Any) -> None:
        if kwargs.get("layout") is not None:
            spy.layouts.append(kwargs["layout"])
        real_config(**kwargs)

    def require_admin() -> None:
        # The first statement of the Users module body.
        spy.users_runs += 1
        real_admin()

    users_stub = MagicMock()
    users_stub.return_value.list_users.return_value = UserPage((), 0)
    with (
        patch("streamlit.navigation", navigation),
        patch("streamlit.set_page_config", set_page_config),
        patch.object(auth, "require_admin", require_admin),
        patch("core.users.UserService", users_stub),
        patch("ui.components.health_status._cached_health", lambda: {"status": "ok"}),
        patch("ui.components.health_status._cached_model_health", lambda: {"status": "ok"}),
    ):
        yield spy


def _open(path: str | None = None) -> AppTest:
    """Return an AppTest that asks for ``/path``; ``st.Page`` hashes its url_path."""
    at = AppTest.from_file(APP)
    if path is not None:
        at._page_hash = calc_hash(path)
    return at


def _signed_in(user: dict[str, Any], path: str | None = None) -> AppTest:
    with patch.object(auth, "current_user", lambda cookie: user):
        return _open(path).run()


def _titles(at: AppTest) -> list[str]:
    return [t.value for t in at.title]


def test_anonymous_sees_login_only(spy: Spy, home_link: MagicMock) -> None:
    at = _open().run()
    assert not at.exception
    assert login_form_shown(at)
    assert len(at.get("page_link")) == 0
    home_link.assert_not_called()
    assert len(spy.calls) == 1
    assert spy.calls[0][1]["position"] == "hidden"


def test_user_menu(spy: Spy) -> None:
    at = _signed_in(USER)
    assert not at.exception
    assert spy.visible() == [
        "Home",
        "Search",
        "Procedures",
        "Ask",
        "Law on a date",
        "Documents",
        "Changes",
        "Account",
    ]
    assert spy.hidden() == ["Fetch a document", "Failed tasks", "Wordings to review", "Users"]
    assert spy.calls[0][1]["position"] == "sidebar"


def test_admin_menu(spy: Spy) -> None:
    at = _signed_in(ADMIN)
    assert not at.exception
    assert spy.visible() == [
        "Home",
        "Search",
        "Procedures",
        "Ask",
        "Law on a date",
        "Documents",
        "Changes",
        "Account",
        "Fetch a document",
        "Failed tasks",
        "Wordings to review",
        "Users",
    ]
    assert spy.hidden() == []


@pytest.mark.parametrize("role", ["guest", "", None])
def test_unknown_or_missing_role(spy: Spy, role: str | None) -> None:
    at = _signed_in(USER | {"role": role})
    assert not at.exception
    assert spy.visible() == ["Home"]
    assert spy.hidden() == [
        "Search",
        "Procedures",
        "Ask",
        "Law on a date",
        "Documents",
        "Changes",
        "Account",
        "Fetch a document",
        "Failed tasks",
        "Wordings to review",
        "Users",
    ]


def test_return_to_the_asked_page(spy: Spy) -> None:
    at = submit_login(_open("users").run(), "admin@x.com")
    assert not at.exception
    assert _titles(at) == ["Users"]
    assert spy.users_runs == 1


def test_failed_login_keeps_the_target(spy: Spy) -> None:
    at = submit_login(_open("users").run(), "admin@x.com", "wrong-pass")
    assert login_form_shown(at)
    at = submit_login(at, "admin@x.com")
    assert not at.exception
    assert _titles(at) == ["Users"]


def test_user_on_an_admin_url(spy: Spy, home_link: MagicMock) -> None:
    at = _signed_in(USER, "users")
    assert not at.exception
    assert [w.value for w in at.warning] == [NO_ACCESS]
    assert home_link.call_args.kwargs == {"label": "Home"}
    assert home_link.call_args.args[0].url_path == ""
    assert spy.users_runs == 0


def test_unknown_role_on_the_ask_url(spy: Spy, home_link: MagicMock) -> None:
    at = _signed_in(USER | {"role": "guest"}, "ask")
    assert not at.exception
    assert [w.value for w in at.warning] == [NO_ACCESS]
    assert _titles(at) == []
    assert len(at.text_area) == 0


def test_anonymous_never_runs_a_page(spy: Spy) -> None:
    at = _open("users").run()
    assert login_form_shown(at)
    assert spy.users_runs == 0


def test_unknown_path_then_login_gives_home(spy: Spy) -> None:
    at = submit_login(_open("nope").run(), "admin@x.com")
    assert not at.exception
    assert _titles(at) == [HOME]


def test_logout_then_another_role_gets_home(spy: Spy) -> None:
    at = submit_login(_open("users").run(), "admin@x.com")
    assert _titles(at) == ["Users"]
    at.button(key="logout_button").click()
    at.run()
    assert login_form_shown(at)
    at = submit_login(at, "user@x.com")
    assert not at.exception
    assert _titles(at) == [HOME]
    assert at.warning == []


def test_login_redirect_comes_before_the_cookie_write(spy: Spy) -> None:
    """A switch ends the run, so a cookie component of that run never reaches the browser."""
    at = submit_login(_open("users").run(), "admin@x.com")
    at.button(key="logout_button").click()
    at.run()
    FakeCookie.calls.clear()
    at_switch: list[list[str]] = []
    real_switch = st.switch_page

    def switch_page(page: Any) -> None:
        at_switch.append(list(FakeCookie.calls))
        real_switch(page)

    with patch("streamlit.switch_page", switch_page):
        at = submit_login(at, "admin@x.com")
    assert _titles(at) == [HOME]
    assert at_switch == [[]]
    assert FakeCookie.calls == ["set"]


@pytest.mark.parametrize(
    ("user", "path", "layout"),
    [
        (ADMIN, "users", "wide"),
        (ADMIN, None, "centered"),
        (ADMIN, "procedures", "centered"),
        (ADMIN, "ask", "centered"),
        (ADMIN, "documents", "centered"),
        (ADMIN, "changes", "centered"),
        (ADMIN, "fetch", "centered"),
        (ADMIN, "failed-tasks", "centered"),
        (ADMIN, "law-review", "wide"),
        (USER, "users", "centered"),
    ],
)
def test_layout_is_set_once_per_run(
    spy: Spy, home_link: MagicMock, user: dict[str, Any], path: str | None, layout: str
) -> None:
    """Two layout calls in one run race in the browser: the first value can win."""
    _signed_in(user, path)
    assert spy.layouts == [layout]


def test_login_form_on_the_users_url_is_centered(spy: Spy) -> None:
    at = _open("users").run()
    assert login_form_shown(at)
    assert spy.layouts == ["centered"]

"""The cookie model renders a component for a write only, never for a read."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any
from unittest.mock import MagicMock, patch

import jwt
import pytest
from factories.auth import COOKIE, KEY, make_token

from ui.components import auth, auth_cookie


@pytest.fixture
def component() -> Iterator[MagicMock]:
    with (
        patch.object(auth_cookie, "_component_func") as func,
        patch("streamlit.markdown"),
    ):
        yield func


@pytest.fixture
def state() -> Iterator[dict[str, Any]]:
    values: dict[str, Any] = {"logout": False, "username": "a@x.com|3"}
    with patch("streamlit.session_state", values):
        yield values


def _model() -> auth_cookie.CookieModel:
    return auth_cookie.CookieModel(COOKIE, KEY, 30)


def test_auth_uses_this_model() -> None:
    assert auth.CookieModel is auth_cookie.CookieModel


def test_read_renders_no_component(component: MagicMock, state: dict[str, Any]) -> None:
    with patch("streamlit.context", MagicMock(cookies={COOKIE: make_token("a@x.com|3")})):
        token = _model().get_cookie()
    assert token is not None
    assert token["username"] == "a@x.com|3"
    component.assert_not_called()


def test_set_renders_one_component_with_the_signed_value(
    component: MagicMock, state: dict[str, Any]
) -> None:
    _model().set_cookie()
    component.assert_called_once()
    kwargs = component.call_args.kwargs
    assert (kwargs["method"], kwargs["cookie"], kwargs["key"]) == ("set", COOKIE, "set")
    assert kwargs["options"]["sameSite"] == "strict"
    assert kwargs["options"]["path"] == "/"
    claims = jwt.decode(kwargs["value"], KEY, algorithms=["HS256"])
    assert claims["username"] == "a@x.com|3"


def test_delete_renders_one_component_and_prints_nothing(
    component: MagicMock, state: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    _model().delete_cookie()
    component.assert_called_once_with(method="delete", cookie=COOKIE, key="delete", default=False)
    assert capsys.readouterr().out == ""

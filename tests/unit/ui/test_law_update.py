"""Home, "Update laws now": who sees the button and what each outcome shows."""

from __future__ import annotations

from collections.abc import Iterator
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
import streamlit as st
from kombu.exceptions import OperationalError
from streamlit.testing.v1 import AppTest

from core.security.rbac import ADMIN, USER, PrivilegeEscalationError
from tasks.celery_app import app
from ui.components import law_update

_COUNTS = {"saved": 1, "unchanged": 2, "failed": 3, "unindexed": 4, "busy": 0}
_ZERO = dict.fromkeys(_COUNTS, 0)


def _page() -> None:
    import streamlit as st

    from ui.components.law_update import render_law_update

    def done() -> None:
        st.session_state["done"] = True

    render_law_update(on_done=done)


@pytest.fixture
def send() -> Iterator[MagicMock]:
    with patch.object(app, "send_task", return_value=SimpleNamespace(id="t1")) as send:
        yield send


def _app(role: str) -> AppTest:
    at = AppTest.from_function(_page, default_timeout=30)
    at.session_state["user"] = {"role": role}
    return at.run()


def _click(at: AppTest, state: str, result: object = None) -> AppTest:
    with patch.object(app, "AsyncResult", return_value=SimpleNamespace(state=state, result=result)):
        at.button[0].click().run()
    assert not at.exception
    return at


def _texts(at: AppTest) -> list[str]:
    return [t.value for t in at.text]


def test_a_user_has_no_button_and_cannot_queue(send: MagicMock) -> None:
    assert not _app(USER).button

    st.session_state["user"] = {"role": USER}
    with pytest.raises(PrivilegeEscalationError):
        law_update._queue()
    send.assert_not_called()


@pytest.mark.parametrize("state", ["PENDING", "STARTED"])
def test_waits_with_the_button_disabled(send: MagicMock, state: str) -> None:
    at = _click(_app(ADMIN), state)

    send.assert_called_once_with("update_law_versions", expires=3600, retry=False)
    assert at.button[0].disabled
    assert _texts(at) == [
        "The update is running." if state == "STARTED" else "The update is queued."
    ]


@pytest.mark.parametrize(
    ("state", "result", "first"),
    [
        (
            "SUCCESS",
            _COUNTS,
            "Update finished. Saved: 1, unchanged: 2, failed: 3, not indexed: 4.",
        ),
        ("SUCCESS", _ZERO | {"busy": 1}, "Another update is already running. Nothing was changed."),
        ("SUCCESS", _ZERO, "No law is set to be updated (LAW_VERSIONS)."),
        ("FAILURE", ValueError("secret"), "The update failed. Look in the worker log."),
        ("REVOKED", None, "The update did not run. Try again."),
    ],
)
def test_shows_the_outcome_and_enables_the_button(
    send: MagicMock, state: str, result: object, first: str
) -> None:
    at = _click(_app(ADMIN), state, result)

    assert _texts(at)[0] == first
    assert not at.button[0].disabled
    assert at.session_state["done"]


def test_stops_asking_after_a_long_wait(send: MagicMock, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(law_update, "_GIVE_UP_SECONDS", -1)

    at = _click(_app(ADMIN), "STARTED")

    assert _texts(at) == ["No result yet. The update may still run. Look in the worker log."]


@pytest.mark.parametrize(
    "error", [OperationalError("down"), RuntimeError(law_update.E_RETRY_LIMIT_EXCEEDED)]
)
def test_says_when_the_queue_is_down(send: MagicMock, error: Exception) -> None:
    send.side_effect = error

    at = _click(_app(ADMIN), "PENDING")

    assert _texts(at) == ["Task queue is not available. Try again later."]
    assert not at.button[0].disabled


def test_says_when_the_status_cannot_be_read(send: MagicMock) -> None:
    broken = MagicMock()
    type(broken).state = property(lambda _: (_ for _ in ()).throw(OperationalError("down")))
    at = _app(ADMIN)
    with patch.object(app, "AsyncResult", return_value=broken):
        at.button[0].click().run()

    assert _texts(at) == ["Task status is not available. Try again later."]

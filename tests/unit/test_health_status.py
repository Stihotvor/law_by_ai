"""Sidebar health line: role gate, rendered text and the 10 s cache."""

from __future__ import annotations

from collections.abc import Iterator
from unittest.mock import MagicMock, patch

import pytest
import streamlit as st
from streamlit.runtime.caching import cache_utils
from streamlit.testing.v1 import AppTest

from ui.components import health_status

DEGRADED = {"postgres": "up", "redis": "down", "status": "degraded"}


def _script() -> None:
    import streamlit as st

    from ui.components.health_status import render_health_status

    role = st.session_state.get("role")
    if role is not None:
        st.session_state["user"] = {"role": role}
    render_health_status()


@pytest.fixture(autouse=True)
def _clear_cache() -> Iterator[None]:
    health_status._cached_health.clear()
    health_status._cached_model_health.clear()
    yield
    health_status._cached_health.clear()
    health_status._cached_model_health.clear()


def _run(role: str | None, mock: MagicMock, times: int = 1) -> AppTest:
    at = AppTest.from_function(_script)
    if role is not None:
        at.session_state["role"] = role
    with patch.object(health_status, "health", mock):
        for _ in range(times):
            at.run()
    assert not at.exception
    return at


def _text(at: AppTest) -> str:
    return " ".join(str(e.value) for e in at.sidebar.caption)


def test_admin_sees_status() -> None:
    mock = MagicMock(return_value=DEGRADED)
    at = _run("admin", mock)
    text = _text(at)
    assert "degraded" in text
    assert "redis" in text
    assert "postgres" not in text


def test_user_sees_nothing_while_the_model_servers_answer() -> None:
    mock = MagicMock(return_value={"embedding": "up", "status": "ok"})
    at = _run("user", mock)
    assert len(at.sidebar.caption) == 0


@pytest.mark.parametrize(
    ("result", "expected"),
    [
        (
            {"embedding": "down", "status": "degraded"},
            "Search is partial: only the word search works now.",
        ),
        (
            {"embedding": "up", "llm": "down", "status": "degraded"},
            "No written answers now: only the articles are shown.",
        ),
    ],
)
def test_user_sees_what_is_lost_and_no_server_name(result: dict[str, str], expected: str) -> None:
    at = _run("user", MagicMock(return_value=result))
    assert _text(at) == expected


def test_user_probes_only_the_model_servers() -> None:
    mock = MagicMock(return_value={"embedding": "up", "status": "ok"})
    _run("user", mock)
    assert set(mock.call_args.args[0]) <= {"embedding", "llm"}


def test_admin_probes_services_and_model_servers_in_one_call() -> None:
    mock = MagicMock(return_value=DEGRADED)
    _run("admin", mock)
    mock.assert_called_once()
    assert {"postgres", "redis", "qdrant", "memgraph", "embedding"} <= set(mock.call_args.args[0])


def test_anonymous_sees_nothing() -> None:
    mock = MagicMock(return_value=DEGRADED)
    at = _run(None, mock)
    assert len(at.sidebar.caption) == 0
    mock.assert_not_called()


def test_reruns_use_the_cache() -> None:
    mock = MagicMock(return_value=DEGRADED)
    _run("admin", mock, times=3)
    assert mock.call_count == 1


def test_ok_status_lists_no_service() -> None:
    mock = MagicMock(return_value={"postgres": "up", "redis": "up", "status": "ok"})
    assert _text(_run("admin", mock)) == "Health: ok"


def test_cache_expires_after_ttl() -> None:
    now = [1000.0]
    mock = MagicMock(return_value=DEGRADED)
    # Streamlit builds its TTL cache with this timer, so a fake clock avoids a real sleep.
    with patch.object(cache_utils, "TTLCACHE_TIMER", lambda: now[0]):
        st.cache_data.clear()  # rebuild the TTL cache with the fake timer
        at = AppTest.from_function(_script)
        at.session_state["role"] = "admin"
        with patch.object(health_status, "health", mock):
            at.run()
            now[0] += 11
            at.run()
    assert mock.call_count == 2


def test_both_down_shows_names_only() -> None:
    down = {"postgres": "down", "redis": "down", "status": "degraded"}
    at = _run("admin", MagicMock(return_value=down))
    assert _text(at) == "Health: degraded (postgres, redis down)"

"""Ask page quota against a live Valkey (``settings.redis_url``).

The page script, the settings and ``ActorThrottle`` are real. Only the store and the
agent are faked, because they must not run over the quota. Skipped if Valkey is
unreachable. Each test uses a new user id, so its key is unique.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
import redis
from streamlit.testing.v1 import AppTest
from users_helpers import CreateKeys

from core.citations import NoReliableAnswer
from core.notices import NOT_LEGAL_ADVICE_NOTICE
from ui.components import auth

pytestmark = pytest.mark.integration

PAGE = str(Path(__file__).resolve().parents[2] / "src" / "ui" / "views" / "ask.py")
THROTTLED = "Too many questions in a short time. Try again later."
LIMIT_DOWN = "Questions are not available now. Try again later."
WINDOW = 120


@pytest.fixture
def agent(monkeypatch: pytest.MonkeyPatch) -> Iterator[MagicMock]:
    """Fake agent and store behind the real page, with a quota of 2 questions."""
    monkeypatch.setenv("ASK_QUESTIONS_MAX", "2")
    monkeypatch.setenv("ASK_QUESTIONS_WINDOW_SECONDS", str(WINDOW))
    fake = MagicMock()
    fake.answer.return_value = NoReliableAnswer((), NOT_LEGAL_ADVICE_NOTICE)
    store = MagicMock()
    store.answer_store.return_value.list_for_user.return_value = []
    store.law_version_store.return_value.loaded.return_value = []
    documents = MagicMock()
    documents.evaluate.side_effect = OSError("no search in this test")
    with (
        patch("ui.components.auth.get_store", lambda: store),
        patch("ui.search_service.get_answer_service", lambda: documents),
        patch("core.security.tenant.get_current_tenant", lambda: "ask-quota-test"),
        patch("agents.bureaucracy_assistant.BureaucracyAssistantAgent", lambda *a: fake),
        # The page runs alone here, with no st.navigation that knows the linked pages.
        patch("streamlit.page_link", lambda *a, **k: None),
    ):
        yield fake


@pytest.fixture
def user_id(redis_client: CreateKeys) -> Iterator[str]:
    uid = f"u-{uuid.uuid4().hex[:12]}"
    yield uid
    redis_client.client.delete(f"ask:question:{uid}")


def _session(user_id: str) -> AppTest:
    at = AppTest.from_file(PAGE)
    at.session_state[auth.SESSION_USER_KEY] = {"id": user_id, "role": "user", "email": "u@x.pl"}
    return at.run()


def _ask(at: AppTest) -> list[Any]:
    at.text_area[0].input("How do I get a PESEL?")
    at.button[0].click()
    at.run()
    assert not at.exception
    return [e.value for e in at.error if not e.value.startswith("The documents cannot")]


def test_two_sessions_share_one_quota(
    redis_client: CreateKeys, agent: MagicMock, user_id: str
) -> None:
    first, second = _session(user_id), _session(user_id)
    assert _ask(first) == []
    assert _ask(second) == []
    assert _ask(second) == [THROTTLED]
    assert _ask(first) == [THROTTLED]
    assert agent.answer.call_count == 2
    ttl: Any = redis_client.client.ttl(f"ask:question:{user_id}")
    assert 0 < ttl <= WINDOW


def test_unreachable_valkey_refuses_the_question(agent: MagicMock, user_id: str) -> None:
    dead = redis.Redis.from_url("redis://127.0.0.1:1/0", socket_connect_timeout=1)
    with patch("ui.components.auth.get_redis", lambda: dead):
        assert _ask(_session(user_id)) == [LIMIT_DOWN]
    assert agent.answer.call_count == 0

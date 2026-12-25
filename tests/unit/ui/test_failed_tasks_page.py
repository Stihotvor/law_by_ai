"""Failed tasks page and re-run: admin only, one send per row, fixed error texts.

No database and no broker: the store is faked one level down and ``send_task`` is patched.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch
from uuid import UUID

import pytest
from streamlit.testing.v1 import AppTest

from core.failed_tasks import FailedTask, FailedTaskStoreError
from core.security.principal import RequestPrincipal, principal_context
from ui.components import auth
from ui.components.no_access import NO_ACCESS_MESSAGE
from ui.failed_tasks_service import RequeueSendError, rerun

PAGE = str(Path(__file__).resolve().parents[3] / "src" / "ui" / "views" / "failed_tasks.py")
WHEN = datetime(2026, 1, 2, 3, 4, tzinfo=UTC)
_RUN_TIMEOUT = 30
FAILED = FailedTask(
    UUID(int=1), "t-1", "fetch_document", "tenant-a",
    {"source": "sejm_eli", "external_id": "DU/2024/1"}, "Boom", "fetch_error", "failed", WHEN, None,
)  # fmt: skip
DONE = replace(FAILED, id=UUID(int=2), task_id="t-2", state="requeued")
KEY = f"failed_rerun_{FAILED.id}"
SECRET = "secret-sql http://internal"  # noqa: S105


@dataclass
class FakeStore:
    rows: list[FailedTask] = field(default_factory=lambda: [FAILED, DONE])
    list_error: Exception | None = None
    marks: list[UUID] = field(default_factory=list)
    marked: list[FailedTask | None] = field(default_factory=lambda: [FAILED, None])

    def failed_task_store(self) -> FakeStore:
        return self

    def list_failed(self, limit: int = 50) -> list[FailedTask]:
        if self.list_error is not None:
            raise self.list_error
        return self.rows

    def mark_requeued(self, failed_task_id: UUID) -> FailedTask | None:
        self.marks.append(failed_task_id)
        return self.marked.pop(0) if self.marked else None


@dataclass
class Env:
    store: FakeStore
    send: MagicMock
    tenant: str | None = "tenant-a"


@pytest.fixture
def env() -> Iterator[Env]:
    state = Env(FakeStore(), MagicMock())
    with (
        patch("ui.components.auth._store", lambda: state.store),
        patch("core.security.tenant.get_current_tenant", lambda: state.tenant),
        patch("tasks.celery_app.app.send_task", state.send),
        # AppTest runs the page in a thread without the context vars: stand in for enter_session.
        patch("ui.failed_tasks_service.require_admin_principal", MagicMock()),
    ):
        yield state


def _admin() -> Any:
    return principal_context(RequestPrincipal(email="a@x.com", role="admin"))


def test_rerun_without_principal_raises_before_store_call() -> None:
    store, send = MagicMock(), MagicMock()
    with patch.object(auth, "current_role", lambda: "admin"), pytest.raises(PermissionError):
        rerun(store, send, UUID(int=1))
    store.mark_requeued.assert_not_called()


def _page(role: str | None = "admin") -> AppTest:
    at = AppTest.from_file(PAGE, default_timeout=_RUN_TIMEOUT)
    if role is not None:
        at.session_state["user"] = {"id": "u1", "role": role, "email": "a@x.com"}
    at.run()
    assert not at.exception
    return at


def _click(at: AppTest) -> AppTest:
    at.button(key=KEY).click()
    at.run()
    assert not at.exception
    return at


def test_admin_sees_rows_and_rerun_on_failed_only(env: Env) -> None:
    at = _page()
    assert [b.key for b in at.button] == [KEY]
    texts = [t.value for t in at.text]
    assert "fetch_document" in texts
    assert "DU/2024/1" in texts
    assert "requeued" in texts


def test_user_role_gets_no_access_and_no_button(env: Env) -> None:
    at = _page("user")
    assert [w.value for w in at.warning] == [NO_ACCESS_MESSAGE]
    assert len(at.button) == 0


def test_no_tenant_shows_no_access(env: Env) -> None:
    env.tenant = None
    at = _page()
    assert [w.value for w in at.warning] == [NO_ACCESS_MESSAGE]
    assert len(at.button) == 0


def test_click_sends_once_with_stored_args_and_tenant_header(env: Env) -> None:
    at = _click(_page())
    env.send.assert_called_once_with(
        "fetch_document",
        kwargs={"source": "sejm_eli", "external_id": "DU/2024/1"},
        headers={"tenant_id": "tenant-a"},
    )
    assert [s.value for s in at.success] == ["The task was queued again."]


def test_double_click_sends_once(env: Env) -> None:
    at = _page()
    at.button(key=KEY).click()
    at.run()
    # A stale second click: the row is no longer failed, the store returns None.
    env.store.rows = [FAILED]
    at = _page()
    at.button(key=KEY).click()
    at.run()
    assert env.send.call_count == 1
    assert len(env.store.marks) == 2
    assert [e.value for e in at.error] == ["The task is not in state failed any more."]


def test_queue_outage_shows_fixed_error(env: Env, caplog: pytest.LogCaptureFixture) -> None:
    env.send.side_effect = ConnectionError(SECRET)
    at = _click(_page())
    assert [e.value for e in at.error] == [
        "The task is marked requeued but the queue was down. It was not sent."
    ]
    assert SECRET not in caplog.text
    assert "ConnectionError" in caplog.text


def test_list_error_text_is_fixed(env: Env) -> None:
    env.store.list_error = FailedTaskStoreError("list_failed", "08006")
    at = _page()
    assert [e.value for e in at.error] == ["Failed tasks cannot be read now."]
    assert len(at.button) == 0


def test_click_permission_error_shows_no_access_and_no_store_call(env: Env) -> None:
    at = _page()
    with patch("ui.failed_tasks_service.rerun", side_effect=PermissionError):
        at.button(key=KEY).click()
        at.run()
    assert not at.exception
    assert [w.value for w in at.warning] == [NO_ACCESS_MESSAGE]
    assert env.store.marks == []
    env.send.assert_not_called()


def test_rerun_for_user_role_raises_before_any_call() -> None:
    store, send = MagicMock(), MagicMock()
    with patch.object(auth, "current_role", lambda: "user"), pytest.raises(PermissionError):
        rerun(store, send, UUID(int=1))
    store.mark_requeued.assert_not_called()
    send.assert_not_called()


def test_rerun_returns_false_and_does_not_send_when_not_failed() -> None:
    store, send = MagicMock(), MagicMock()
    store.mark_requeued.return_value = None
    with patch.object(auth, "current_role", lambda: "admin"), _admin():
        assert rerun(store, send, UUID(int=1)) is False
    send.assert_not_called()


def test_rerun_send_failure_raises_without_chaining() -> None:
    store, send = MagicMock(), MagicMock(side_effect=OSError(SECRET))
    store.mark_requeued.return_value = FAILED
    with (
        patch.object(auth, "current_role", lambda: "admin"),
        _admin(),
        pytest.raises(RequeueSendError) as e,
    ):
        rerun(store, send, FAILED.id)
    assert e.value.__cause__ is None
    assert SECRET not in repr(e.value.args)


def test_no_session_renders_nothing(env: Env) -> None:
    at = _page(None)
    assert len(at.button) == 0


def test_index_task_shows_its_document_and_is_sent_again_with_it(env: Env) -> None:
    row = replace(FAILED, task_name="index_document", args={"document_id": "doc-9"})
    env.store.rows, env.store.marked = [row], [row]
    at = _page()
    assert "doc-9" in [t.value for t in at.text]
    _click(at)
    env.send.assert_called_once_with(
        "index_document", kwargs={"document_id": "doc-9"}, headers={"tenant_id": "tenant-a"}
    )

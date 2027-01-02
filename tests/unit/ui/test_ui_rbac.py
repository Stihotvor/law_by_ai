"""RBAC per view: role user sees no write widget, admin sees them, no session renders none.

``admin_only`` is unit-tested here too. The page list by role (``app._page_list``) cannot
be imported (``app.py`` is a script), so ``test_navigation.py`` (``test_user_menu`` and
``test_unknown_or_missing_role``) covers that role user hides Fetch and Users.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch
from uuid import UUID

import pytest
from streamlit.testing.v1 import AppTest

from core.document_versions import ChangePage, DocumentChange
from core.documents import DocumentPage, DocumentSummary
from core.failed_tasks import FailedTask
from core.security.rbac import PrivilegeEscalationError
from core.users import UserPage, UserRecord
from ui.components import auth

VIEWS = Path(__file__).resolve().parents[3] / "src" / "ui" / "views"
_RUN_TIMEOUT = 30
WHEN = datetime(2026, 1, 2, 3, 4, tzinfo=UTC)
# Write widgets per view, by button key (form submit buttons use "FormSubmitter:<form>-<label>").
WRITE_KEYS = {
    "fetch": {"FormSubmitter:fetch-Fetch document"},
    "documents": {"documents_approve", "documents_reject"},
    "failed_tasks": {"failed_rerun_00000000-0000-0000-0000-000000000001"},
    "procedures": {"FormSubmitter:upload_procedure-Import procedure"},
    "users": {"deactivate_u-2", "setrole_u-2_admin", "reset_password_u-2"},
}
WRITE_LABELS = {"users": {"Create user"}}


class _DocStore:
    """Read and review calls of the documents page; writes are never reached by these tests."""

    def answer_store(self) -> MagicMock:
        store = MagicMock()
        store.list_for_user.return_value = []
        return store

    def version_store(self) -> MagicMock:
        store = MagicMock()
        change = DocumentChange("id1", "T", "src-a", False, 1, WHEN)
        store.list_changes.return_value = ChangePage((change,), False)
        return store

    def procedure_repository(self) -> object:
        return object()

    def failed_task_store(self) -> MagicMock:
        store = MagicMock()
        store.list_failed.return_value = [
            FailedTask(
                UUID(int=1),
                "t-1",
                "fetch_document",
                "tenant-a",
                {"source": "s", "external_id": "e"},
                "Boom",
                "fetch_error",
                "failed",
                WHEN,
                None,
            )
        ]
        return store

    def list_document_sources(self, **kwargs: Any) -> list[str]:
        return ["src-a"]

    def list_documents(self, **kwargs: Any) -> DocumentPage:
        return DocumentPage((DocumentSummary("id1", "T", "src-a", "needs_review", WHEN, False),), 1)

    def get_document(self, document_id: str, **kwargs: Any) -> dict[str, Any]:
        return {
            "id": "id1",
            "title": "T",
            "content": "body",
            "source": "src-a",
            "source_url": "https://example.org/a",
            "last_updated": WHEN.isoformat(),
            "metadata": {},
            "status": "needs_review",
        }


def _record(uid: str, email: str, role: str) -> UserRecord:
    return {
        "id": uid,
        "tenant_id": "t-1",
        "email": email,
        "role": role,
        "name": email.split("@")[0],
        "is_active": True,
    }


@pytest.fixture(autouse=True)
def fakes() -> Iterator[None]:
    users = MagicMock()
    users.return_value.list_users.return_value = UserPage(
        (_record("u-1", "admin@x.com", "admin"), _record("u-2", "bob@x.com", "user")), 2
    )
    procedures = MagicMock()
    procedures.return_value.list_procedures.return_value = []
    with (
        patch("ui.components.auth._store", lambda: _DocStore()),
        patch("ui.components.auth._redis_client", lambda: object()),
        patch(
            "core.security.actor_throttle.ActorThrottle",
            lambda *a, **k: MagicMock(hit=lambda *a, **k: True),
        ),
        patch("core.security.tenant.get_current_tenant", lambda: "tenant-a"),
        patch("core.users.UserService", users),
        patch("core.procedures.ProcedureService", procedures),
    ):
        yield


def _run(view: str, role: str | None) -> AppTest:
    at = AppTest.from_file(str(VIEWS / f"{view}.py"), default_timeout=_RUN_TIMEOUT)
    if role is not None:
        at.session_state["user"] = {"id": "u-1", "role": role, "email": "a@x.com"}
    at.session_state["documents_user"] = "u-1"
    at.session_state["documents_selected"] = "id1"
    at.run()
    assert not at.exception
    return at


def _shown(at: AppTest, view: str) -> set[str]:
    """Return the write widgets of *view* found on the page (by key or label)."""
    keys = {str(b.key) for b in at.button}
    labels = {b.label for b in at.button}
    return (keys & WRITE_KEYS[view]) | (labels & WRITE_LABELS.get(view, set()))


def _expected(view: str) -> set[str]:
    return WRITE_KEYS[view] | WRITE_LABELS.get(view, set())


@pytest.mark.parametrize("view", list(WRITE_KEYS))
def test_user_sees_no_write_widget(view: str) -> None:
    assert _shown(_run(view, "user"), view) == set()


@pytest.mark.parametrize("view", list(WRITE_KEYS))
def test_admin_sees_the_write_widgets(view: str) -> None:
    assert _shown(_run(view, "admin"), view) == _expected(view)


@pytest.mark.parametrize("view", list(WRITE_KEYS))
def test_no_session_renders_no_write_widget(view: str) -> None:
    at = _run(view, None)
    assert _shown(at, view) == set()
    assert len(at.dataframe) == 0


def test_ask_has_no_admin_only_widget() -> None:
    every_write = set().union(*WRITE_KEYS.values())
    for role in ("user", "admin"):
        at = _run("ask", role)
        assert {str(b.key) for b in at.button} & every_write == set()
        assert len(at.text_area) == 1
    assert len(_run("ask", None).text_area) == 0


def test_changes_has_no_write_widget() -> None:
    for role in ("user", "admin"):
        assert {str(b.key) for b in _run("changes", role).button} == {"changes_open_id1_1"}
    assert len(_run("changes", None).button) == 0


# --- admin_only -------------------------------------------------------------------


def _guarded(a: int, b: int = 1) -> int:
    """Add."""
    return a + b


def _call_as(role: str) -> int:
    with patch.object(auth, "current_role", lambda: role):
        return auth.admin_only(_guarded)(2, b=3)


def test_admin_only_lets_admin_pass() -> None:
    assert _call_as("admin") == 5


@pytest.mark.parametrize("role", ["user", "", "guest"])
def test_admin_only_refuses_other_roles(role: str) -> None:
    with pytest.raises(PermissionError) as info:
        _call_as(role)
    assert isinstance(info.value, PrivilegeEscalationError)


def test_admin_only_does_not_run_the_function_for_a_user() -> None:
    func = MagicMock(__name__="f")
    with patch.object(auth, "current_role", lambda: "user"), pytest.raises(PermissionError):
        auth.admin_only(func)()
    func.assert_not_called()


def test_admin_only_keeps_metadata() -> None:
    wrapped = auth.admin_only(_guarded)
    assert wrapped.__name__ == "_guarded"
    assert wrapped.__doc__ == "Add."
    assert wrapped.__wrapped__ is _guarded  # type: ignore[attr-defined]

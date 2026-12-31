"""``own_credentials`` and ``change_own_password`` with a mocked session.

Unit tests: the predicates and the audit row. The real queries and the trigger run in
``tests/integration/test_change_own_password.py``.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest
from sqlalchemy.dialects import postgresql

from core.security import PrincipalRequiredError, tenant_context
from plugins.relational_db import user_store
from plugins.relational_db.postgres import PostgreSQLStore

EMAIL = "me@x.pl"


def _store(monkeypatch: pytest.MonkeyPatch, row: Any) -> tuple[PostgreSQLStore, MagicMock]:
    session = MagicMock()
    session.__enter__.return_value = session
    session.execute.return_value.one_or_none.return_value = row
    store = PostgreSQLStore()
    monkeypatch.setattr(store, "_ensure_initialized", lambda: None)
    monkeypatch.setattr(user_store, "Session", lambda _engine: session)
    return store, session


def _statements(session: MagicMock) -> list[tuple[str, dict[str, Any]]]:
    compiled = [
        c.args[0].compile(dialect=postgresql.dialect()) for c in session.execute.call_args_list
    ]
    return [(str(c), dict(c.params)) for c in compiled]


@pytest.mark.parametrize(
    ("row", "found"),
    [(SimpleNamespace(id="u1", password_hash="h"), ("u1", "h")), (None, None)],  # noqa: S106
)
def test_own_credentials_reads_the_active_user_of_the_tenant(
    monkeypatch: pytest.MonkeyPatch, row: Any, found: tuple[str, str] | None
) -> None:
    store, session = _store(monkeypatch, row)

    with tenant_context("t1"):
        assert store.own_credentials(email=EMAIL) == found

    ((sql, params),) = _statements(session)
    assert "users.is_active" in sql
    assert (params["tenant_id_1"], params["email_1"]) == ("t1", EMAIL)


def test_change_updates_the_checked_hash_and_audits(monkeypatch: pytest.MonkeyPatch) -> None:
    store, session = _store(monkeypatch, SimpleNamespace(id="u1", session_version=4))

    with tenant_context("t1"):
        assert store.change_own_password(email=EMAIL, old_hash="old", new_hash="new") == 4

    (update_sql, update), (audit_sql, audit) = _statements(session)
    assert "users.is_active" in update_sql
    assert "users.password_hash = " in update_sql
    assert (update["tenant_id_1"], update["password_hash_1"], update["password_hash"]) == (
        "t1",
        "old",
        "new",
    )
    assert audit_sql.startswith("INSERT INTO admin_action_audit")
    assert (audit["actor_id"], audit["target_id"], audit["action"]) == (
        "u1",
        "u1",
        "reset_password",
    )


def test_no_match_writes_no_audit(monkeypatch: pytest.MonkeyPatch) -> None:
    store, session = _store(monkeypatch, None)

    with tenant_context("t1"):
        assert store.change_own_password(email=EMAIL, old_hash="old", new_hash="new") is None

    assert len(_statements(session)) == 1


def test_no_tenant_runs_no_sql(monkeypatch: pytest.MonkeyPatch) -> None:
    store, session = _store(monkeypatch, None)

    assert store.own_credentials(email=EMAIL) is None
    with pytest.raises(PrincipalRequiredError):
        store.change_own_password(email=EMAIL, old_hash="old", new_hash="new")

    session.execute.assert_not_called()

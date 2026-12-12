"""Unit checks for the audit-actions revision: statements, lock order, guarded downgrade.

The revision runs against a fake ``op`` that records ``op.execute`` statements. The
live checks are in ``tests/integration/test_migration_audit_actions_role_bump.py``.
"""

import importlib.util
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

VERSIONS = Path(__file__).resolve().parents[2] / "migrations" / "versions"
REVISION_FILE = next(VERSIONS.glob("*_audit_actions_and_role_session_bump.py"))
AUDIT = "public.admin_action_audit"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("audit_actions_revision", REVISION_FILE)
    assert spec
    assert spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _Result:
    def __init__(self, value: int) -> None:
        self._value = value

    def scalar_one(self) -> int:
        return self._value


class _FakeBind:
    def __init__(self, new_rows: int, statements: list[str]) -> None:
        self._new_rows = new_rows
        self._statements = statements

    def execute(self, sql: Any, params: Any = None) -> _Result:
        text = " ".join(str(sql).split())
        assert "count(*)" in text
        self._statements.append(text)
        return _Result(self._new_rows)


class _FakeOp:
    def __init__(self, new_rows: int = 0) -> None:
        self.statements: list[str] = []
        self._bind = _FakeBind(new_rows, self.statements)

    def execute(self, sql: Any) -> None:
        self.statements.append(" ".join(str(sql).split()))

    def get_bind(self) -> _FakeBind:
        return self._bind


def _run(fake: _FakeOp, step: str) -> list[str]:
    module = _load()
    vars(module)["op"] = fake
    getattr(module, step)()
    return fake.statements


def _index(statements: list[str], prefix: str) -> int:
    found = [i for i, s in enumerate(statements) if s.startswith(prefix)]
    assert len(found) == 1, (prefix, statements)
    return found[0]


def test_revision_follows_the_source_url_norm_revision() -> None:
    assert _load().down_revision == "a8d3f6b21c09"


def test_upgrade_sets_lock_timeout_first() -> None:
    assert _run(_FakeOp(), "upgrade")[0] == "SET LOCAL lock_timeout = '5s'"


def test_upgrade_check_lists_exactly_six_names() -> None:
    statements = _run(_FakeOp(), "upgrade")
    sql = statements[_index(statements, f"ALTER TABLE {AUDIT} ADD CONSTRAINT")]
    assert "ck_admin_action_audit_action" in sql
    names = (
        "'create_user', 'deactivate_user', 'activate_user', "
        "'promote_user', 'demote_user', 'reset_password'"
    )
    assert f"CHECK (action IN ({names}))" in sql


def test_upgrade_trigger_fires_on_role_and_compares_old_and_new() -> None:
    statements = _run(_FakeOp(), "upgrade")
    sql = statements[_index(statements, "CREATE TRIGGER trg_users_session_version")]
    assert "BEFORE UPDATE OF is_active, password_hash, role ON users" in sql
    for column in ("is_active", "password_hash", "role"):
        assert f"OLD.{column} IS DISTINCT FROM NEW.{column}" in sql


def test_upgrade_locks_users_before_the_audit_table() -> None:
    statements = _run(_FakeOp(), "upgrade")
    assert _index(statements, "DROP TRIGGER") < _index(statements, "CREATE TRIGGER")
    assert _index(statements, "CREATE TRIGGER") < _index(statements, f"ALTER TABLE {AUDIT} DROP")


def test_downgrade_restores_the_old_trigger_before_touching_the_audit_table() -> None:
    statements = _run(_FakeOp(), "downgrade")
    assert statements[0] == "SET LOCAL lock_timeout = '5s'"
    sql = statements[_index(statements, "CREATE TRIGGER trg_users_session_version")]
    assert "BEFORE UPDATE OF is_active, password_hash ON users" in sql
    assert "role" not in sql
    assert _index(statements, "CREATE TRIGGER") < _index(
        statements, f"ALTER TABLE {AUDIT} NO FORCE"
    )


def test_downgrade_without_new_rows_restores_two_name_check_and_force() -> None:
    statements = _run(_FakeOp(new_rows=0), "downgrade")
    check = statements[_index(statements, f"ALTER TABLE {AUDIT} ADD CONSTRAINT")]
    assert "CHECK (action IN ('create_user', 'deactivate_user'))" in check
    assert "action <> ALL(:names)" in statements[_index(statements, "SELECT")]
    assert statements[-1] == f"ALTER TABLE {AUDIT} FORCE ROW LEVEL SECURITY"


def test_downgrade_with_new_rows_raises_before_the_check_is_restored() -> None:
    fake = _FakeOp(new_rows=2)
    module = _load()
    vars(module)["op"] = fake
    with pytest.raises(RuntimeError, match="2 rows"):
        module.downgrade()
    restored = [
        s
        for s in fake.statements
        if "ADD CONSTRAINT" in s or s.endswith(" FORCE ROW LEVEL SECURITY")
    ]
    assert [s for s in restored if "NO FORCE" not in s] == []

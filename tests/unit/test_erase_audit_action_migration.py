"""Unit checks for revision ``c7e2b95a4d18``: statements and the guarded downgrade.

The live round trip is in ``tests/integration/test_erase_user_data.py``.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest

from unit.test_audit_actions_role_bump_migration import _FakeOp

VERSIONS = Path(__file__).resolve().parents[2] / "migrations" / "versions"
REVISION_FILE = next(VERSIONS.glob("*_audit_action_erase_user_data.py"))
AUDIT = "public.admin_action_audit"
SIX = (
    "'create_user', 'deactivate_user', 'activate_user', "
    "'promote_user', 'demote_user', 'reset_password'"
)


def _module(fake: _FakeOp) -> ModuleType:
    spec = importlib.util.spec_from_file_location("erase_audit_revision", REVISION_FILE)
    assert spec
    assert spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    vars(module)["op"] = fake
    return module


def test_upgrade_adds_the_seventh_name() -> None:
    fake = _FakeOp()
    _module(fake).upgrade()
    assert fake.statements[0] == "SET LOCAL lock_timeout = '5s'"
    assert f"CHECK (action IN ({SIX}, 'erase_user_data'))" in fake.statements[-1]


def test_downgrade_restores_six_names_and_force() -> None:
    fake = _FakeOp()
    _module(fake).downgrade()
    assert f"CHECK (action IN ({SIX}))" in fake.statements[-2]
    assert fake.statements[-1] == f"ALTER TABLE {AUDIT} FORCE ROW LEVEL SECURITY"


def test_downgrade_with_an_erasure_row_changes_no_check() -> None:
    fake = _FakeOp(new_rows=1)
    with pytest.raises(RuntimeError, match="1 rows with action erase_user_data"):
        _module(fake).downgrade()
    assert not any("CONSTRAINT" in s for s in fake.statements)

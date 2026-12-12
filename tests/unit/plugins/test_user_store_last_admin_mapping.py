"""The 23514 mapping of the role UPDATE in ``user_store`` with a fake ``IntegrityError``.

No integration scenario reaches it (the actor lock keeps one admin in the set), so it
is defence in depth and is checked here only.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy.exc import IntegrityError

from core.users.errors import LastAdminError
from plugins.relational_db.user_store import _update_role


class _FailingSession:
    def __init__(self, error: Exception) -> None:
        self.error = error

    def execute(self, _stmt: Any) -> Any:
        raise self.error


def _integrity_error(sqlstate: str, constraint: str) -> IntegrityError:
    orig = SimpleNamespace(sqlstate=sqlstate, diag=SimpleNamespace(constraint_name=constraint))
    return IntegrityError("UPDATE", {}, orig)  # type: ignore[arg-type]


def _update(error: IntegrityError) -> bool:
    return _update_role(_FailingSession(error), "u-3", "t-a", "user")  # type: ignore[arg-type]


# Scenario: Trigger refusal maps to LastAdminError
def test_trigger_refusal_maps_to_last_admin() -> None:
    error = _integrity_error("23514", "trg_users_last_admin")
    with pytest.raises(LastAdminError) as caught:
        _update(error)
    assert caught.value.__cause__ is error


# Scenario: Other constraint is not mapped
@pytest.mark.parametrize(
    ("sqlstate", "constraint"), [("23514", "ck_users_role"), ("23505", "trg_users_last_admin")]
)
def test_other_constraint_is_reraised(sqlstate: str, constraint: str) -> None:
    error = _integrity_error(sqlstate, constraint)
    with pytest.raises(IntegrityError) as caught:
        _update(error)
    assert caught.value is error

"""Erasure of stored user data in the user service, checked against a fake repository."""

from __future__ import annotations

import inspect
import logging
from collections.abc import Callable

import pytest
from fakes.users import ADMIN_PASSWORD, TENANT, FakeRepo

from core.security import (
    PrincipalRequiredError,
    RequestPrincipal,
    principal_context,
    tenant_context,
)
from core.users import UserNotFoundError, UserService, erase_own_data


@pytest.mark.parametrize("changed", [True, False])
@pytest.mark.usefixtures("as_admin")
def test_admin_erases_a_user_and_the_log_names_both(
    service: UserService, repo: FakeRepo, caplog: pytest.LogCaptureFixture, changed: bool
) -> None:
    repo.erase_result = changed
    with caplog.at_level(logging.INFO):
        assert service.erase_user_data("U2", admin_password=ADMIN_PASSWORD) is changed
    assert repo.writes == [("erase_user_data", {"user_id": "U2", "actor_id": "A1"})]
    record = next(r for r in caplog.records if r.getMessage().startswith("user audit"))
    fields = vars(record)
    assert fields["action"] == "erase_user_data"
    assert (fields["actor_id"], fields["target_id"], fields["changed"]) == ("A1", "U2", changed)


@pytest.mark.usefixtures("as_admin")
def test_refused_admin_erasure_is_logged_and_raised(
    service: UserService, repo: FakeRepo, caplog: pytest.LogCaptureFixture
) -> None:
    repo.erase_result = UserNotFoundError("gone")
    with pytest.raises(UserNotFoundError):
        service.erase_user_data("U2", admin_password=ADMIN_PASSWORD)
    assert "user action refused action=erase_user_data error=UserNotFoundError" in caplog.text


@pytest.mark.parametrize("role", ["user", "admin"])
@pytest.mark.parametrize("changed", [True, False])
def test_own_erasure_acts_on_the_principal(repo: FakeRepo, role: str, changed: bool) -> None:
    repo.erase_result = changed
    principal = RequestPrincipal(" Me@X.pl ", role)
    with tenant_context(TENANT), principal_context(principal):
        assert erase_own_data(repo) is changed
    assert repo.writes == [("erase_own_data", {"email": "me@x.pl"})]


def test_own_erasure_cannot_name_another_user() -> None:
    fn: Callable[..., bool] = erase_own_data
    assert list(inspect.signature(fn).parameters) == ["repo"]


@pytest.mark.parametrize(
    ("tenant", "principal"),
    [
        (None, RequestPrincipal("me@x.pl", "user")),
        ("", RequestPrincipal("me@x.pl", "user")),
        (TENANT, None),
        (TENANT, RequestPrincipal("  ", "user")),
    ],
)
def test_own_erasure_needs_a_tenant_and_a_principal(
    repo: FakeRepo,
    tenant: str | None,
    principal: RequestPrincipal | None,
    caplog: pytest.LogCaptureFixture,
) -> None:
    with (
        tenant_context(tenant),
        principal_context(principal),
        pytest.raises(PrincipalRequiredError),
    ):
        erase_own_data(repo)
    assert repo.calls == []
    assert "user action refused action=erase_own_data" in caplog.text

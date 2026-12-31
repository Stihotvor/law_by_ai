"""``change_own_password``: order of the checks, throttle and tenant/principal binding."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fakes.users import FakeLimiter

from core.security import (
    PrincipalRequiredError,
    RequestPrincipal,
    hash_password,
    principal_context,
    tenant_context,
)
from core.users import (
    StepUpFailedError,
    StepUpThrottledError,
    UserCreateRefusedError,
    change_own_password,
)

CURRENT = "current-password-1"
NEW = "brand-new-password-2"
EMAIL = "me@x.pl"


class Repo:
    def __init__(self) -> None:
        self.row: tuple[str, str] | None = ("u1", hash_password(CURRENT))
        self.changes: list[dict[str, str]] = []
        self.version: int | None = 7

    def own_credentials(self, *, email: str) -> tuple[str, str] | None:
        assert email == EMAIL
        return self.row

    def change_own_password(self, **kwargs: str) -> int | None:
        self.changes.append(kwargs)
        return self.version


@pytest.fixture
def signed_in() -> Iterator[None]:
    with tenant_context("t1"), principal_context(RequestPrincipal(email=EMAIL, role="user")):
        yield


def _change(repo: Repo, limiter: FakeLimiter, current: str = CURRENT, new: str = NEW) -> int:
    return change_own_password(repo, limiter, current=current, new=new)  # type: ignore[arg-type]


@pytest.mark.usefixtures("signed_in")
def test_changes_and_clears_the_count() -> None:
    repo, limiter = Repo(), FakeLimiter()
    assert _change(repo, limiter) == 7
    assert limiter.hits == limiter.resets == ["u1"]
    assert repo.changes[0]["email"] == EMAIL
    assert repo.row is not None
    assert repo.changes[0]["old_hash"] == repo.row[1]
    assert repo.changes[0]["new_hash"] != NEW


@pytest.mark.usefixtures("signed_in")
def test_wrong_current_password_counts_and_changes_nothing() -> None:
    repo, limiter = Repo(), FakeLimiter()
    with pytest.raises(StepUpFailedError):
        _change(repo, limiter, current="wrong-password-000")
    assert (limiter.hits, limiter.resets, repo.changes) == (["u1"], [], [])


@pytest.mark.usefixtures("signed_in")
def test_over_the_limit_refuses_the_right_password() -> None:
    repo, limiter = Repo(), FakeLimiter()
    limiter.allow = False
    with pytest.raises(StepUpThrottledError):
        _change(repo, limiter)
    assert repo.changes == []


@pytest.mark.usefixtures("signed_in")
@pytest.mark.parametrize("new", ["short", "x" * 73, CURRENT])
def test_bad_new_password_is_refused_without_an_attempt(new: str) -> None:
    repo, limiter = Repo(), FakeLimiter()
    with pytest.raises(UserCreateRefusedError):
        _change(repo, limiter, new=new)
    assert (limiter.hits, repo.changes) == ([], [])


@pytest.mark.usefixtures("signed_in")
@pytest.mark.parametrize("gone", ["row", "version"])
def test_inactive_or_changed_user_is_refused(gone: str) -> None:
    repo = Repo()
    setattr(repo, gone, None)
    with pytest.raises(PrincipalRequiredError):
        _change(repo, FakeLimiter())


def test_needs_a_principal_and_a_tenant() -> None:
    with tenant_context("t1"), pytest.raises(PrincipalRequiredError):
        _change(Repo(), FakeLimiter())
    with (
        principal_context(RequestPrincipal(email=EMAIL, role="user")),
        pytest.raises(PrincipalRequiredError),
    ):
        _change(Repo(), FakeLimiter())

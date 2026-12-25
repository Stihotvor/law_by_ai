"""UserService step-up: the acting admin's own password guards every admin action."""

from __future__ import annotations

import logging
from collections.abc import Callable

import pytest
from fakes.users import ADMIN_PASSWORD, TENANT, FakeLimiter, FakeRepo
from fakes.valkey import FakeRedis
from redis.exceptions import ConnectionError as RedisConnectionError

from core.security import (
    PrincipalRequiredError,
    RequestPrincipal,
    principal_context,
    tenant_context,
)
from core.security.actor_throttle import ActorThrottle
from core.users import StepUpFailedError, StepUpThrottledError, UserService

WRONG = "wrong-admin-pass-1"
NEW = "correct-horse-1"
Call = Callable[[UserService, str], object]
CALLS: dict[str, Call] = {
    "create_user": lambda s, p: s.create_user("n@x.pl", NEW, "user", "N", admin_password=p),
    "deactivate_user": lambda s, p: s.deactivate_user("U2", admin_password=p),
    "activate_user": lambda s, p: s.activate_user("U2", admin_password=p),
    "set_role": lambda s, p: s.set_role("U2", "admin", admin_password=p),
    "erase_user_data": lambda s, p: s.erase_user_data("U2", admin_password=p),
    "reset_password": lambda s, p: s.reset_password("U2", NEW, admin_password=p),
}
every_action = pytest.mark.parametrize("action", sorted(CALLS))


@every_action
@pytest.mark.usefixtures("as_admin")
def test_right_password_runs_the_action_and_clears_the_count(
    service: UserService, repo: FakeRepo, step_up_limiter: FakeLimiter, action: str
) -> None:
    CALLS[action](service, ADMIN_PASSWORD)
    assert len(repo.writes) == 1
    assert step_up_limiter.hits == ["A1"]
    assert step_up_limiter.resets == ["A1"]


@every_action
@pytest.mark.parametrize("password", [WRONG, "", ADMIN_PASSWORD + " ", "x" * 200])
@pytest.mark.usefixtures("as_admin")
def test_wrong_password_changes_nothing_and_keeps_the_count(
    service: UserService,
    repo: FakeRepo,
    limiter: FakeLimiter,
    reset_limiter: FakeLimiter,
    step_up_limiter: FakeLimiter,
    action: str,
    password: str,
) -> None:
    with pytest.raises(StepUpFailedError):
        CALLS[action](service, password)
    assert repo.writes == []
    assert step_up_limiter.hits == ["A1"]
    assert step_up_limiter.resets == []
    assert (limiter.hits, reset_limiter.hits) == ([], [])


@every_action
@pytest.mark.usefixtures("as_admin")
def test_over_the_limit_the_right_password_is_refused_unchecked(
    service: UserService, repo: FakeRepo, step_up_limiter: FakeLimiter, action: str
) -> None:
    step_up_limiter.allow = False
    with pytest.raises(StepUpThrottledError):
        CALLS[action](service, ADMIN_PASSWORD)
    assert [name for name, _ in repo.calls] == ["find_active_admin"]


@every_action
@pytest.mark.parametrize("broken", ["hit", "reset"])
@pytest.mark.usefixtures("as_admin")
def test_redis_failure_blocks_the_action(
    service: UserService, repo: FakeRepo, step_up_limiter: FakeLimiter, action: str, broken: str
) -> None:
    error = RedisConnectionError("down")
    if broken == "hit":
        step_up_limiter.allow = error
    else:
        step_up_limiter.reset_error = error
    with pytest.raises(RedisConnectionError):
        CALLS[action](service, ADMIN_PASSWORD)
    assert repo.writes == []


@every_action
@pytest.mark.usefixtures("as_admin")
def test_actor_gone_between_the_checks_is_refused(
    service: UserService,
    repo: FakeRepo,
    action: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(repo, "admin_password_hash", lambda user_id: None)
    with pytest.raises(PrincipalRequiredError):
        CALLS[action](service, ADMIN_PASSWORD)
    assert repo.writes == []


def test_non_admin_never_reaches_the_step_up(
    service: UserService, step_up_limiter: FakeLimiter
) -> None:
    with (
        tenant_context(TENANT),
        principal_context(RequestPrincipal("a@x.pl", "user")),
        pytest.raises(PrincipalRequiredError),
    ):
        service.deactivate_user("U2", admin_password=ADMIN_PASSWORD)
    assert step_up_limiter.hits == []


@pytest.mark.usefixtures("as_admin")
def test_list_needs_no_step_up(service: UserService, step_up_limiter: FakeLimiter) -> None:
    service.list_users()
    assert step_up_limiter.hits == []


@pytest.mark.usefixtures("as_admin")
def test_one_limit_covers_all_actions(repo: FakeRepo) -> None:
    """Wrong guesses spread over the actions share one count; a right one clears it."""
    throttle = ActorThrottle(FakeRedis(), 3, 900, "user:stepup:")
    service = UserService(repo, FakeLimiter(), FakeLimiter(), throttle)
    for action in ("deactivate_user", "set_role"):
        with pytest.raises(StepUpFailedError):
            CALLS[action](service, WRONG)
    CALLS["activate_user"](service, ADMIN_PASSWORD)
    for action in ("create_user", "reset_password", "set_role"):
        with pytest.raises(StepUpFailedError):
            CALLS[action](service, WRONG)
    with pytest.raises(StepUpThrottledError):
        CALLS["deactivate_user"](service, ADMIN_PASSWORD)
    assert [name for name, _ in repo.writes] == ["activate_user"]


@every_action
@pytest.mark.usefixtures("as_admin")
def test_refusal_is_logged_without_the_password(
    service: UserService, caplog: pytest.LogCaptureFixture, action: str
) -> None:
    caplog.set_level(logging.DEBUG)
    with pytest.raises(StepUpFailedError):
        CALLS[action](service, WRONG)
    (record,) = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert record.__dict__["error"] == "StepUpFailedError"
    assert record.__dict__["actor_id"] == "A1"
    assert WRONG not in repr(record.__dict__) + record.getMessage()

"""User service: principal binding, input checks, hashing and audit.

Uses only the ``UserRepository``, ``CreateRateLimiter`` and
``ResetRateLimiter`` ports. The tenant
comes from the context and is never an argument. Logs never hold a password or a password hash.
"""

from __future__ import annotations

import logging
from types import TracebackType

from core.security import (
    PrincipalRequiredError,
    get_current_tenant,
    get_principal,
    hash_password,
    require_admin_principal,
)
from core.security.emails import normalise_email
from core.security.rbac import valid_role

from .errors import (
    LastAdminError,
    SelfDeactivationError,
    SelfPasswordResetError,
    SelfRoleChangeError,
    UserCreateRefusedError,
    UserCreateThrottledError,
    UserNotFoundError,
)
from .ports import CreateRateLimiter, ResetRateLimiter, UserRecord, UserRepository
from .rules import create_input_problems, password_problems

_log = logging.getLogger(__name__)

# Known refusals: logged at WARNING with the actor id, the action and the class name.
_REFUSALS: tuple[type[Exception], ...] = (
    PrincipalRequiredError,
    LastAdminError,
    SelfDeactivationError,
    SelfPasswordResetError,
    SelfRoleChangeError,
    UserCreateRefusedError,
    UserCreateThrottledError,
    UserNotFoundError,
)


class _RefusalLog:
    """Log a known refusal raised inside the block; never the message or the input."""

    def __init__(self, action: str) -> None:
        self.action = action
        self.actor_id: str | None = None

    def __enter__(self) -> _RefusalLog:
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        if kind is None or not issubclass(kind, _REFUSALS):
            return
        _log.warning(
            "user action refused action=%s error=%s actor_id=%s",
            self.action,
            kind.__name__,
            self.actor_id,
            extra={"actor_id": self.actor_id, "action": self.action, "error": kind.__name__},
        )


class UserService:
    """Admin-only user management in the current tenant."""

    def __init__(
        self, repo: UserRepository, limiter: CreateRateLimiter, reset_limiter: ResetRateLimiter
    ) -> None:
        self._repo = repo
        self._limiter = limiter
        self._reset_limiter = reset_limiter

    def _actor(self) -> UserRecord:
        """Return the active admin row of the current principal in the current tenant."""
        if not get_current_tenant():
            raise PrincipalRequiredError("no tenant is set")
        principal = require_admin_principal()
        actor = self._repo.find_active_admin(normalise_email(principal.email))
        if actor is None:
            raise PrincipalRequiredError("request principal is not an active admin")
        return actor

    def create_user(self, email: str, password: str, role: str, name: str) -> UserRecord:
        """Count the attempt of the acting admin, then validate, hash and insert a new user.

        Every attempt that passes the actor check counts, also one with invalid input.
        The service still counts every attempt it receives; the page stops typos before the call.

        Raises:
            PrincipalRequiredError: no tenant, or the caller is not an active admin.
            UserCreateThrottledError: the actor is over the create limit (before input checks).
            UserCreateRefusedError: invalid input or a taken email.
            RedisError: the limiter is unreachable (fail closed, nothing is inserted).

        Known refusals are logged at WARNING before they propagate.
        """
        with _RefusalLog("create_user") as refusal:
            actor = self._actor()
            refusal.actor_id = actor["id"]
            if not self._limiter.hit(actor["id"]):
                raise UserCreateThrottledError("too many user creations, try again later")
            email = normalise_email(email)
            problems = create_input_problems(email, password, role, name)
            if problems:
                raise UserCreateRefusedError("; ".join(problems))
            record = self._repo.insert_user(
                email=email,
                password_hash=hash_password(password),
                role=role,
                name=name,
                actor_id=actor["id"],
            )
        _audit(actor["id"], record["id"], "create_user", changed=True)
        return record

    def deactivate_user(self, user_id: str) -> bool:
        """Deactivate *user_id*; return ``True`` if the row changed.

        Port errors (not found, self, last admin) propagate unchanged.
        Known refusals are logged at WARNING before they propagate.
        """
        with _RefusalLog("deactivate_user") as refusal:
            actor = self._actor()
            refusal.actor_id = actor["id"]
            changed = self._repo.deactivate_user(user_id, actor_id=actor["id"])
        _audit(actor["id"], user_id, "deactivate_user", changed=changed)
        return changed

    def activate_user(self, user_id: str) -> bool:
        """Activate *user_id*; return ``True`` if the row changed.

        Port errors (not found, actor not an admin) propagate unchanged.
        Known refusals are logged at WARNING before they propagate.
        """
        with _RefusalLog("activate_user") as refusal:
            actor = self._actor()
            refusal.actor_id = actor["id"]
            changed = self._repo.activate_user(user_id, actor_id=actor["id"])
        _audit(actor["id"], user_id, "activate_user", changed=changed)
        return changed

    def set_role(self, user_id: str, role: str) -> bool:
        """Set the role of *user_id*; return ``True`` if the row changed.

        Raises ``UserCreateRefusedError`` for an unknown role (before any store call).
        Port errors (not found, self, last admin) propagate unchanged.
        Known refusals are logged at WARNING before they propagate.
        """
        with _RefusalLog("set_role") as refusal:
            actor = self._actor()
            refusal.actor_id = actor["id"]
            if not valid_role(role):
                raise UserCreateRefusedError("The role is not valid.")
            changed = self._repo.set_role(user_id, role, actor_id=actor["id"])
        _audit(actor["id"], user_id, "set_role", changed=changed, role=role)
        return changed

    def reset_password(self, user_id: str, password: str) -> None:
        """Set a new password for *user_id*; the target's sessions end.

        Order: actor, own row, password rule (not counted), throttle, hash, store.

        Raises:
            PrincipalRequiredError: no tenant, or the caller is not an active admin.
            SelfPasswordResetError: *user_id* is the acting admin.
            UserCreateRefusedError: the password breaks the rule.
            UserCreateThrottledError: the actor is over the reset limit.
            RedisError: the limiter is unreachable (fail closed, nothing is changed).
        Port errors (not found, self, actor) propagate unchanged.
        Known refusals are logged at WARNING before they propagate.
        """
        with _RefusalLog("reset_password") as refusal:
            actor = self._actor()
            refusal.actor_id = actor["id"]
            if user_id == actor["id"]:
                raise SelfPasswordResetError("cannot reset own password")
            problems = password_problems(password)
            if problems:
                raise UserCreateRefusedError("; ".join(problems))
            if not self._reset_limiter.hit(actor["id"]):
                raise UserCreateThrottledError("too many password resets, try again later")
            changed = self._repo.reset_password(
                user_id, hash_password(password), actor_id=actor["id"]
            )
        _audit(actor["id"], user_id, "reset_password", changed=changed)

    def erase_user_data(self, user_id: str) -> bool:
        """Erase the stored data of *user_id*; return ``True`` if there was any.

        Port errors (not found, actor not an admin) propagate unchanged.
        Known refusals are logged at WARNING before they propagate.
        """
        with _RefusalLog("erase_user_data") as refusal:
            actor = self._actor()
            refusal.actor_id = actor["id"]
            changed = self._repo.erase_user_data(user_id, actor_id=actor["id"])
        _audit(actor["id"], user_id, "erase_user_data", changed=changed)
        return changed

    def list_users(self) -> list[UserRecord]:
        """Return the users of the current tenant (no password hashes)."""
        with _RefusalLog("list_users"):
            self._actor()
        return self._repo.list_users()


def erase_own_data(repo: UserRepository) -> bool:
    """Erase the stored data of the signed-in user; return ``True`` if there was any.

    Takes no user id: the user comes from the request principal, so no caller can name
    another user. Raises ``PrincipalRequiredError`` without a tenant or a principal, or when
    the user is not active any more.
    """
    with _RefusalLog("erase_own_data"):
        principal = get_principal()
        if not get_current_tenant() or principal is None or not principal.email.strip():
            raise PrincipalRequiredError("no tenant or no request principal is set")
        changed = repo.erase_own_data(email=normalise_email(principal.email))
    _log.info(
        "user audit action=%s",
        "erase_own_data",
        extra={"action": "erase_own_data", "changed": changed},
    )
    return changed


def _audit(
    actor_id: str, target_id: str, action: str, *, changed: bool, role: str | None = None
) -> None:
    extra: dict[str, object] = {
        "actor_id": actor_id,
        "target_id": target_id,
        "action": action,
        "changed": changed,
    }
    if role is not None:
        extra["role"] = role
    _log.info("user audit action=%s", action, extra=extra)

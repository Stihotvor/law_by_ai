"""User service: principal binding, input checks, hashing and audit.

Uses only the ports of ``core.users.ports``. The tenant comes from the context and is
never an argument. Logs never hold a password or a password hash.

Every action that changes a user needs a step-up: the acting admin sends their own
password (``admin_password``) and the service checks it before anything else.
"""

from __future__ import annotations

import logging
from types import TracebackType

from core.security import (
    PrincipalRequiredError,
    check_password,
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
    StepUpFailedError,
    StepUpThrottledError,
    UserCreateRefusedError,
    UserCreateThrottledError,
    UserNotFoundError,
)
from .ports import (
    CreateRateLimiter,
    ResetRateLimiter,
    StepUpLimiter,
    UserPage,
    UserRecord,
    UserRepository,
)
from .rules import create_input_problems, password_problems, role_action

_log = logging.getLogger(__name__)

# Known refusals: logged at WARNING with the actor id, the action and the class name.
_REFUSALS: tuple[type[Exception], ...] = (
    PrincipalRequiredError,
    LastAdminError,
    SelfDeactivationError,
    SelfPasswordResetError,
    SelfRoleChangeError,
    StepUpFailedError,
    StepUpThrottledError,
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
        self,
        repo: UserRepository,
        limiter: CreateRateLimiter,
        reset_limiter: ResetRateLimiter,
        step_up_limiter: StepUpLimiter,
    ) -> None:
        self._repo = repo
        self._limiter = limiter
        self._reset_limiter = reset_limiter
        self._step_up_limiter = step_up_limiter

    def _actor(self) -> UserRecord:
        """Return the active admin row of the current principal in the current tenant."""
        if not get_current_tenant():
            raise PrincipalRequiredError("no tenant is set")
        principal = require_admin_principal()
        actor = self._repo.find_active_admin(normalise_email(principal.email))
        if actor is None:
            raise PrincipalRequiredError("request principal is not an active admin")
        return actor

    def _step_up(self, actor_id: str, admin_password: str) -> None:
        """Check the acting admin's own password; every admin action calls this first.

        The attempt is counted before the check, so parallel guesses cannot pass the
        limit. A right password clears the count.

        Raises:
            StepUpThrottledError: over the attempt limit (also with the right password).
            PrincipalRequiredError: the actor stopped being an active admin.
            StepUpFailedError: the password is wrong.
            RedisError: the limiter is unreachable (fail closed, nothing is changed).
        """
        if not self._step_up_limiter.hit(actor_id):
            raise StepUpThrottledError("too many password attempts, try again later")
        stored = self._repo.admin_password_hash(actor_id)
        if stored is None:
            raise PrincipalRequiredError("request principal is not an active admin")
        if not check_password(admin_password, stored):
            raise StepUpFailedError("the admin password is wrong")
        self._step_up_limiter.reset(actor_id)

    def create_user(
        self, email: str, password: str, role: str, name: str, *, admin_password: str
    ) -> UserRecord:
        """Check the step-up, count the attempt, then validate, hash and insert a new user.

        Every attempt that passes the step-up counts, also one with invalid input.
        The service still counts every attempt it receives; the page stops typos before the call.

        Raises:
            PrincipalRequiredError: no tenant, or the caller is not an active admin.
            StepUpThrottledError, StepUpFailedError: see ``_step_up``.
            UserCreateThrottledError: the actor is over the create limit (before input checks).
            UserCreateRefusedError: invalid input or a taken email.
            RedisError: a limiter is unreachable (fail closed, nothing is inserted).

        Known refusals are logged at WARNING before they propagate.
        """
        with _RefusalLog("create_user") as refusal:
            actor = self._actor()
            refusal.actor_id = actor["id"]
            self._step_up(actor["id"], admin_password)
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

    def deactivate_user(self, user_id: str, *, admin_password: str) -> bool:
        """Deactivate *user_id*; return ``True`` if the row changed.

        Step-up errors (see ``_step_up``) come first; no store write follows them.
        Port errors (not found, self, last admin) propagate unchanged.
        Known refusals are logged at WARNING before they propagate.
        """
        with _RefusalLog("deactivate_user") as refusal:
            actor = self._actor()
            refusal.actor_id = actor["id"]
            self._step_up(actor["id"], admin_password)
            changed = self._repo.deactivate_user(user_id, actor_id=actor["id"])
        _audit(actor["id"], user_id, "deactivate_user", changed=changed)
        return changed

    def activate_user(self, user_id: str, *, admin_password: str) -> bool:
        """Activate *user_id*; return ``True`` if the row changed.

        Step-up errors (see ``_step_up``) come first; no store write follows them.
        Port errors (not found, actor not an admin) propagate unchanged.
        Known refusals are logged at WARNING before they propagate.
        """
        with _RefusalLog("activate_user") as refusal:
            actor = self._actor()
            refusal.actor_id = actor["id"]
            self._step_up(actor["id"], admin_password)
            changed = self._repo.activate_user(user_id, actor_id=actor["id"])
        _audit(actor["id"], user_id, "activate_user", changed=changed)
        return changed

    def set_role(self, user_id: str, role: str, *, admin_password: str) -> bool:
        """Set the role of *user_id*; return ``True`` if the row changed.

        Raises ``UserCreateRefusedError`` for an unknown role (before any store call).
        Step-up errors (see ``_step_up``) come first; no store write follows them.
        Port errors (not found, self, last admin) propagate unchanged.
        Known refusals are logged at WARNING before they propagate. The log uses the action
        name of the audit row (``promote_user`` or ``demote_user``).
        """
        action = role_action(role) if valid_role(role) else "set_role"
        with _RefusalLog(action) as refusal:
            actor = self._actor()
            refusal.actor_id = actor["id"]
            self._step_up(actor["id"], admin_password)
            if not valid_role(role):
                raise UserCreateRefusedError("The role is not valid.")
            changed = self._repo.set_role(user_id, role, actor_id=actor["id"])
        _audit(actor["id"], user_id, action, changed=changed, role=role)
        return changed

    def reset_password(self, user_id: str, password: str, *, admin_password: str) -> None:
        """Set a new password for *user_id*; the target's sessions end.

        Order: actor, step-up, own row, password rule (not counted), throttle, hash, store.

        Raises:
            PrincipalRequiredError: no tenant, or the caller is not an active admin.
            StepUpThrottledError, StepUpFailedError: see ``_step_up``.
            SelfPasswordResetError: *user_id* is the acting admin.
            UserCreateRefusedError: the password breaks the rule.
            UserCreateThrottledError: the actor is over the reset limit.
            RedisError: a limiter is unreachable (fail closed, nothing is changed).
        Port errors (not found, self, actor) propagate unchanged.
        Known refusals are logged at WARNING before they propagate.
        """
        with _RefusalLog("reset_password") as refusal:
            actor = self._actor()
            refusal.actor_id = actor["id"]
            self._step_up(actor["id"], admin_password)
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

    def erase_user_data(self, user_id: str, *, admin_password: str) -> bool:
        """Erase the stored data of *user_id*; return ``True`` if there was any.

        Step-up errors (see ``_step_up``) come first; no store write follows them.
        Port errors (not found, actor not an admin) propagate unchanged.
        Known refusals are logged at WARNING before they propagate.
        """
        with _RefusalLog("erase_user_data") as refusal:
            actor = self._actor()
            refusal.actor_id = actor["id"]
            self._step_up(actor["id"], admin_password)
            changed = self._repo.erase_user_data(user_id, actor_id=actor["id"])
        _audit(actor["id"], user_id, "erase_user_data", changed=changed)
        return changed

    def list_users(self, *, search: str = "", offset: int = 0, limit: int = 20) -> UserPage:
        """Return one page of the users of the current tenant (no password hashes).

        Argument errors of the port propagate unchanged.
        """
        with _RefusalLog("list_users"):
            self._actor()
        return self._repo.list_users(search=search, offset=offset, limit=limit)

    def find_user(self, user_id: str) -> UserRecord | None:
        """Return the user of the current tenant with this id, else ``None``."""
        with _RefusalLog("find_user"):
            self._actor()
        return self._repo.find_user(user_id)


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


def change_own_password(
    repo: UserRepository, limiter: StepUpLimiter, *, current: str, new: str
) -> int:
    """Change the password of the signed-in user; return the new session version.

    Takes no user id: the user comes from the request principal. The other sessions of
    the user end. Order: own row, password rule (not counted), throttle, current
    password, hash, store.

    Raises:
        PrincipalRequiredError: no tenant or principal, or the user is not active, or
            the password changed while this call ran.
        UserCreateRefusedError: the new password breaks the rule or equals the current one.
        StepUpThrottledError: over the attempt limit (also with the right password).
        StepUpFailedError: the current password is wrong.
        RedisError: the limiter is unreachable (fail closed, nothing is changed).
    """
    with _RefusalLog("change_own_password") as refusal:
        principal = get_principal()
        if not get_current_tenant() or principal is None or not principal.email.strip():
            raise PrincipalRequiredError("no tenant or no request principal is set")
        email = normalise_email(principal.email)
        found = repo.own_credentials(email=email)
        if found is None:
            raise PrincipalRequiredError("request principal is not an active user")
        user_id, stored = found
        refusal.actor_id = user_id
        problems = password_problems(new)
        if problems or new == current:
            raise UserCreateRefusedError("; ".join(problems) or "the new password is the same")
        if not limiter.hit(user_id):
            raise StepUpThrottledError("too many password attempts, try again later")
        if not check_password(current, stored):
            raise StepUpFailedError("the current password is wrong")
        limiter.reset(user_id)
        version = repo.change_own_password(
            email=email, old_hash=stored, new_hash=hash_password(new)
        )
        if version is None:
            raise PrincipalRequiredError("the user changed during the password change")
    _audit(user_id, user_id, "change_own_password", changed=True)
    return version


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

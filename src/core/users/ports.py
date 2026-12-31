"""Port between the user service and the user store."""

from dataclasses import dataclass
from typing import Protocol, TypedDict


class UserRecord(TypedDict):
    """Public view of a user row. Never holds a password hash or session version."""

    id: str
    tenant_id: str
    email: str
    role: str
    name: str
    is_active: bool


@dataclass(frozen=True)
class UserPage:
    """One page of users ordered by email, and the number of all matching users."""

    rows: tuple[UserRecord, ...]
    total: int


class UserRepository(Protocol):
    """Tenant-scoped user store. Every method reads the tenant from the context."""

    def find_active_admin(self, email: str) -> UserRecord | None:
        """Return the active admin with this exact email, else ``None``.

        Returns ``None`` with no tenant set. Raises no domain error.
        """
        ...

    def admin_password_hash(self, user_id: str) -> str | None:
        """Return the password hash of an active admin of the current tenant, else ``None``.

        Only for the step-up check; the hash never leaves the service. Returns ``None``
        with no tenant set. Raises no domain error.
        """
        ...

    def own_credentials(self, *, email: str) -> tuple[str, str] | None:
        """Return (id, password hash) of the active user with exactly *email*, else ``None``.

        Only for ``change_own_password``; the hash never leaves the service. Returns
        ``None`` with no tenant set. Raises no domain error.
        """
        ...

    def change_own_password(self, *, email: str, old_hash: str, new_hash: str) -> int | None:
        """Replace *old_hash* with *new_hash*; return the new session version.

        Returns ``None``, and changes nothing, when the tenant has no active user with
        exactly *email* and *old_hash*.

        Raises ``PrincipalRequiredError`` when no tenant is set (before any SQL).
        """
        ...

    def insert_user(
        self, *, email: str, password_hash: str, role: str, name: str, actor_id: str
    ) -> UserRecord:
        """Insert an active user in the current tenant and return it.

        The store re-checks *actor_id* as an active admin in the same transaction and
        appends a ``create_user`` audit row for it.

        Raises, in check order:
            PrincipalRequiredError: no tenant is set (before any SQL), or the actor
                is not an active admin of the tenant (nothing is inserted).
            UserCreateRefusedError: the email is taken (``uq_users_email``).
        Other DB errors are re-raised unmapped.
        """
        ...

    def list_users(self, *, search: str = "", offset: int = 0, limit: int = 20) -> UserPage:
        """Return one page of the users of the current tenant ordered by email.

        *search* is a literal part of the email, without regard to case; empty text
        matches every user. Returns an empty page with no tenant set.

        Raises, before any SQL:
            UserSearchError: *search* is too long or holds a NUL character.
            ValueError: *offset* or *limit* is out of range (see ``core.users.rules``).
        DB errors propagate unmapped.
        """
        ...

    def find_user(self, user_id: str) -> UserRecord | None:
        """Return the user with this id, else ``None`` (missing or in another tenant).

        Returns ``None`` with no tenant set. DB errors propagate unmapped.
        """
        ...

    def deactivate_user(self, user_id: str, *, actor_id: str) -> bool:
        """Deactivate a user; ``True`` if a row changed, ``False`` if already inactive.

        Raises, in check order:
            PrincipalRequiredError: no tenant is set (before any SQL).
            UserNotFoundError: the id is missing or in another tenant.
            SelfDeactivationError: ``user_id == actor_id``.
            PrincipalRequiredError: the actor is not an active admin of the tenant.
            LastAdminError: the target is an admin and the locked active-admin set
                holds the target and has one row or fewer.
        An already inactive target is not in the locked set, so it returns ``False``.
        """
        ...

    def activate_user(self, user_id: str, *, actor_id: str) -> bool:
        """Activate a user; ``True`` if a row changed, ``False`` if already active.

        Raises, in check order:
            PrincipalRequiredError: no tenant is set (before any SQL).
            UserNotFoundError: the id is missing or in another tenant.
            PrincipalRequiredError: the actor is not an active admin of the tenant.
        """
        ...

    def set_role(self, user_id: str, role: str, *, actor_id: str) -> bool:
        """Set the role of an active user; ``True`` if a row changed.

        Raises, in check order:
            PrincipalRequiredError: no tenant is set (before any SQL).
            UserNotFoundError: the id is missing or in another tenant.
            SelfRoleChangeError: ``user_id == actor_id``.
            PrincipalRequiredError: the actor is not an active admin of the tenant.
            LastAdminError: the target is an admin and the locked active-admin set
                holds the target and has one row or fewer.
        An inactive target or an equal role returns ``False``.
        """
        ...

    def reset_password(self, user_id: str, password_hash: str, *, actor_id: str) -> bool:
        """Set a new password hash for a user; ``True`` if the hash changed.

        Raises, in check order:
            PrincipalRequiredError: no tenant is set (before any SQL).
            UserNotFoundError: the id is missing or in another tenant.
            SelfPasswordResetError: ``user_id == actor_id``.
            PrincipalRequiredError: the actor is not an active admin of the tenant.
        The target may be inactive or an admin. An equal hash returns ``False``.
        """
        ...

    def erase_user_data(self, user_id: str, *, actor_id: str) -> bool:
        """Erase the stored answers, citations and ticks of a user; ``True`` if any existed.

        Raises, in check order:
            PrincipalRequiredError: no tenant is set (before any SQL).
            UserNotFoundError: the id is missing or in another tenant.
            PrincipalRequiredError: the actor is not an active admin of the tenant.
        The target may be inactive, an admin or the actor. The user row stays.
        """
        ...

    def erase_own_data(self, *, email: str) -> bool:
        """Erase the stored data of the active user with exactly *email*; ``True`` if any existed.

        Raises ``PrincipalRequiredError`` when no tenant is set (before any SQL) or when
        the tenant has no active user with this email.
        """
        ...


class CreateRateLimiter(Protocol):
    """Counts user-create attempts per acting admin."""

    def hit(self, actor_id: str) -> bool:
        """Count one attempt of *actor_id*; return ``False`` when the count is above the limit.

        May raise ``RedisError`` (the limiter store is unreachable).
        """
        ...


class ResetRateLimiter(Protocol):
    """Counts password-reset attempts per acting admin."""

    def hit(self, actor_id: str) -> bool:
        """Count one attempt of *actor_id*; return ``False`` when the count is above the limit.

        May raise ``RedisError`` (the limiter store is unreachable).
        """
        ...


class StepUpLimiter(Protocol):
    """Counts own-password attempts per acting admin; a right password clears the count."""

    def hit(self, actor_id: str) -> bool:
        """Count one attempt of *actor_id*; return ``False`` when the count is above the limit.

        May raise ``RedisError`` (the limiter store is unreachable).
        """
        ...

    def reset(self, actor_id: str) -> None:
        """Clear the count of *actor_id*. May raise ``RedisError``."""
        ...

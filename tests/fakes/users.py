"""Hand-written fakes for the user service: a ``UserRepository`` and a rate limiter."""

from __future__ import annotations

from typing import Any

from core.security import hash_password
from core.users import UserPage, UserRecord

TENANT = "t1"
ADMIN_PASSWORD = "own-admin-pass-1"  # noqa: S105 (test value)
Calls = list[tuple[str, dict[str, Any]]]


def user_record(user_id: str, email: str, role: str = "user") -> UserRecord:
    return UserRecord(id=user_id, tenant_id=TENANT, email=email, role=role, name="", is_active=True)


class FakeRepo:
    """In-memory UserRepository that records every call."""

    def __init__(self, admin: UserRecord | None = None) -> None:
        self.admin: UserRecord | None = admin or user_record("A1", "a@x.pl", "admin")
        self.admin_password = ADMIN_PASSWORD
        self.calls: Calls = []
        self.writes: Calls = []
        self.deactivate_result: bool | Exception = True
        self.activate_result: bool | Exception = True
        self.set_role_result: bool | Exception = True
        self.reset_result: bool | Exception = True
        self.erase_result: bool | Exception = True

    def find_active_admin(self, email: str) -> UserRecord | None:
        self.calls.append(("find_active_admin", {"email": email}))
        if self.admin is None or self.admin["email"] != email:
            return None
        return self.admin

    def admin_password_hash(self, user_id: str) -> str | None:
        self.calls.append(("admin_password_hash", {"user_id": user_id}))
        if self.admin is None or self.admin["id"] != user_id:
            return None
        return hash_password(self.admin_password)

    def own_credentials(self, *, email: str) -> tuple[str, str] | None:
        self.calls.append(("own_credentials", {"email": email}))
        return None

    def change_own_password(self, *, email: str, old_hash: str, new_hash: str) -> int | None:
        self.writes.append(("change_own_password", {"email": email}))
        return None

    def insert_user(
        self, *, email: str, password_hash: str, role: str, name: str, actor_id: str
    ) -> UserRecord:
        args = {
            "email": email,
            "password_hash": password_hash,
            "role": role,
            "name": name,
            "actor_id": actor_id,
        }
        self.calls.append(("insert_user", args))
        self.writes.append(("insert_user", args))
        return UserRecord(
            id="U9", tenant_id=TENANT, email=email, role=role, name=name, is_active=True
        )

    def list_users(self, *, search: str = "", offset: int = 0, limit: int = 20) -> UserPage:
        self.calls.append(("list_users", {"search": search, "offset": offset, "limit": limit}))
        rows = (self.admin,) if self.admin else ()
        return UserPage(rows, len(rows))

    def find_user(self, user_id: str) -> UserRecord | None:
        self.calls.append(("find_user", {"user_id": user_id}))
        return self.admin if self.admin and self.admin["id"] == user_id else None

    def deactivate_user(self, user_id: str, *, actor_id: str) -> bool:
        args = {"user_id": user_id, "actor_id": actor_id}
        self.calls.append(("deactivate_user", args))
        if isinstance(self.deactivate_result, Exception):
            raise self.deactivate_result
        self.writes.append(("deactivate_user", args))
        return self.deactivate_result

    def activate_user(self, user_id: str, *, actor_id: str) -> bool:
        args = {"user_id": user_id, "actor_id": actor_id}
        self.calls.append(("activate_user", args))
        if isinstance(self.activate_result, Exception):
            raise self.activate_result
        self.writes.append(("activate_user", args))
        return self.activate_result

    def set_role(self, user_id: str, role: str, *, actor_id: str) -> bool:
        args = {"user_id": user_id, "role": role, "actor_id": actor_id}
        self.calls.append(("set_role", args))
        if isinstance(self.set_role_result, Exception):
            raise self.set_role_result
        self.writes.append(("set_role", args))
        return self.set_role_result

    def reset_password(self, user_id: str, password_hash: str, *, actor_id: str) -> bool:
        args = {"user_id": user_id, "password_hash": password_hash, "actor_id": actor_id}
        self.calls.append(("reset_password", args))
        if isinstance(self.reset_result, Exception):
            raise self.reset_result
        self.writes.append(("reset_password", args))
        return self.reset_result

    def erase_user_data(self, user_id: str, *, actor_id: str) -> bool:
        return self._erase("erase_user_data", {"user_id": user_id, "actor_id": actor_id})

    def erase_own_data(self, *, email: str) -> bool:
        return self._erase("erase_own_data", {"email": email})

    def _erase(self, name: str, args: dict[str, Any]) -> bool:
        self.calls.append((name, args))
        if isinstance(self.erase_result, Exception):
            raise self.erase_result
        self.writes.append((name, args))
        return self.erase_result


class FakeLimiter:
    """Rate limiter that records each hit and reset; hits also go in *log* when given.

    ``allow`` is the result of ``hit``; an exception there is raised instead.
    """

    def __init__(self, log: Calls | None = None) -> None:
        self.hits: list[str] = []
        self.resets: list[str] = []
        self.allow: bool | Exception = True
        self.reset_error: Exception | None = None
        self._log = log

    def hit(self, actor_id: str) -> bool:
        self.hits.append(actor_id)
        if self._log is not None:
            self._log.append(("hit", {"actor_id": actor_id}))
        if isinstance(self.allow, Exception):
            raise self.allow
        return self.allow

    def reset(self, actor_id: str) -> None:
        if self.reset_error is not None:
            raise self.reset_error
        self.resets.append(actor_id)

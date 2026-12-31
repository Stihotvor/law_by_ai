"""User/tenant methods of the PostgreSQL store (issue #52, ADR-0013).

:class:`UserStoreMixin` holds the ``users`` and ``tenants`` queries.
:class:`~plugins.relational_db.postgres.PostgreSQLStore` inherits it and provides
``_engine`` and ``_ensure_initialized``. Row-level security scopes these queries to
the current tenant (see :func:`plugins.relational_db.postgres.apply_tenant_rls`).
Login, which runs before a tenant is known, calls the ``auth_lookup_user`` function.
"""

from __future__ import annotations

import uuid
from typing import Any, Protocol

from sqlalchemy import Engine, delete, func, insert, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from core.security import PrincipalRequiredError, get_current_tenant, hash_password
from core.security.emails import normalise_email
from core.users.errors import (
    LastAdminError,
    SelfDeactivationError,
    SelfPasswordResetError,
    SelfRoleChangeError,
    UserCreateRefusedError,
    UserNotFoundError,
)
from core.users.ports import UserPage, UserRecord
from core.users.rules import check_user_list_args, role_action
from plugins.relational_db.mappers import tenant_to_dict as _tenant_to_dict
from plugins.relational_db.mappers import user_to_dict as _user_to_dict
from plugins.relational_db.mappers import user_to_record as _user_to_record
from plugins.relational_db.tenant_models import (
    AdminActionAudit,
    AnswerRow,
    ProgressRow,
    Tenant,
    User,
)

__all__ = ["UserStoreMixin"]

# Login lookup (SECURITY DEFINER): the login columns of one user in any tenant.
_AUTH_LOOKUP_SQL = text("SELECT * FROM public.auth_lookup_user(:email)")
_LOGIN_KEYS = (
    "id",
    "tenant_id",
    "email",
    "role",
    "name",
    "is_active",
    "password_hash",
    "session_version",
)
# Only this (SQLSTATE, constraint) pair maps to UserCreateRefusedError.
_DUPLICATE_EMAIL = ("23505", "uq_users_email")


def _is_duplicate_email(exc: IntegrityError) -> bool:
    """True only for a unique violation (23505) on ``uq_users_email``."""
    diag = getattr(exc.orig, "diag", None)
    found = (getattr(exc.orig, "sqlstate", None), getattr(diag, "constraint_name", None))
    return found == _DUPLICATE_EMAIL


# Only this (SQLSTATE, constraint) pair maps to LastAdminError.
_LAST_ADMIN_TRIGGER = ("23514", "trg_users_last_admin")


def _is_last_admin_trigger(exc: IntegrityError) -> bool:
    """True only for a check violation (23514) raised by ``trg_users_last_admin``."""
    diag = getattr(exc.orig, "diag", None)
    found = (getattr(exc.orig, "sqlstate", None), getattr(diag, "constraint_name", None))
    return found == _LAST_ADMIN_TRIGGER


def _require_tenant() -> str:
    """Current tenant; ``PrincipalRequiredError`` when none is set (before any SQL)."""
    tenant = get_current_tenant()
    if not tenant:
        raise PrincipalRequiredError("A tenant is required.")
    return tenant


def _read_target_role(session: Session, user_id: str, tenant: str) -> str:
    """Target role by a non-locking read under RLS; missing or foreign -> ``UserNotFoundError``."""
    stmt = select(User.role).where(User.id == user_id, User.tenant_id == tenant)
    role = session.execute(stmt).scalar_one_or_none()
    if role is None:
        raise UserNotFoundError("The user was not found.")
    return role


def _lock_actor(session: Session, actor_id: str, tenant: str) -> None:
    """Lock the acting admin row ``FOR SHARE``; no row -> ``PrincipalRequiredError``.

    Under READ COMMITTED a concurrent deactivation of the actor either blocks this
    lock until it commits (the row then drops out) or has not started. Two creates
    share the lock and do not wait on each other.
    """
    stmt = (
        select(User.id)
        .where(User.id == actor_id, User.tenant_id == tenant, User.role == "admin", User.is_active)
        .with_for_update(read=True)
    )
    if session.execute(stmt).scalar_one_or_none() is None:
        raise PrincipalRequiredError("The acting admin is not active.")


def _lock_admins_or_refuse(session: Session, user_id: str, actor_id: str, tenant: str) -> None:
    """Lock the tenant's active admins in id order; check the actor and the last admin.

    The actor is an admin, so this one ordered pass also locks it: refuse with
    ``PrincipalRequiredError`` when it is not in the set, before the last-admin check.
    No ``LIMIT`` and no ``SKIP LOCKED``: two racing sessions queue on the same set.
    """
    stmt = (
        select(User.id)
        .where(User.tenant_id == tenant, User.role == "admin", User.is_active)
        .order_by(User.id)
        .with_for_update()
    )
    locked = list(session.execute(stmt).scalars().all())
    if actor_id not in locked:
        raise PrincipalRequiredError("The acting admin is not active.")
    if len(locked) <= 1 and user_id in locked:
        raise LastAdminError("The last active admin cannot be changed.")


def _lock_actor_and_target(session: Session, user_id: str, actor_id: str, tenant: str) -> None:
    """Lock the actor and target rows in one statement ordered by id.

    Every action on one user takes this lock (or the ordered admin pass), so two actions
    at once queue instead of a deadlock. Two separate locks would deadlock: two admins who
    activate each other, or a reset against a deactivation of the same user. One
    ``ORDER BY id`` statement takes both in the same order, which also matches the
    ordered admin pass of :func:`_lock_admins_or_refuse`. The actor must be an active admin, else
    ``PrincipalRequiredError``; when actor and target are the same, one row is both.
    """
    stmt = (
        select(User.id, User.role, User.is_active)
        .where(User.tenant_id == tenant, User.id.in_([actor_id, user_id]))
        .order_by(User.id)
        .with_for_update()
    )
    rows = session.execute(stmt).all()
    if not any(r[0] == actor_id and r[1] == "admin" and r[2] for r in rows):
        raise PrincipalRequiredError("The acting admin is not active.")


def _set_active(session: Session, user_id: str, tenant: str, active: bool) -> bool:
    """Set ``is_active`` to *active* where it differs; True when one row changed.

    The trigger bumps ``session_version`` on a changed row.
    """
    stmt = (
        update(User)
        .where(User.id == user_id, User.tenant_id == tenant, User.is_active != active)
        .values(is_active=active)
        .returning(User.id)
        .execution_options(synchronize_session=False)
    )
    return session.execute(stmt).scalar_one_or_none() is not None


def _set_password_hash(session: Session, user_id: str, tenant: str, password_hash: str) -> bool:
    """Set ``password_hash`` where it differs; True when one row changed.

    The trigger bumps ``session_version`` on a changed row. The target may be inactive.
    """
    stmt = (
        update(User)
        .where(User.id == user_id, User.tenant_id == tenant, User.password_hash != password_hash)
        .values(password_hash=password_hash)
        .returning(User.id)
        .execution_options(synchronize_session=False)
    )
    return session.execute(stmt).scalar_one_or_none() is not None


def _update_role(session: Session, user_id: str, tenant: str, role: str) -> bool:
    """Set ``role`` of an active user where it differs; True when one row changed.

    Only this UPDATE is mapped: the last-admin trigger becomes ``LastAdminError``.
    """
    stmt = (
        update(User)
        .where(User.id == user_id, User.tenant_id == tenant, User.is_active, User.role != role)
        .values(role=role)
        .returning(User.id)
        .execution_options(synchronize_session=False)
    )
    try:
        return session.execute(stmt).scalar_one_or_none() is not None
    except IntegrityError as exc:
        if _is_last_admin_trigger(exc):
            raise LastAdminError("The last active admin cannot be changed.") from exc
        raise


def _record_action(
    session: Session, *, tenant: str, actor_id: str, action: str, target_id: str
) -> None:
    """Append one ``admin_action_audit`` row in the caller's transaction (append-only table)."""
    session.execute(
        insert(AdminActionAudit).values(
            tenant_id=tenant, actor_id=actor_id, action=action, target_id=target_id
        )
    )


def _erase_rows(session: Session, *, tenant: str, user_id: str, actor_id: str) -> bool:
    """Delete the answers and ticks of a user; True when at least one row existed.

    The caller holds the user row ``FOR UPDATE``. A write of an answer or a tick needs a
    key share lock on that row (its foreign key), so it commits before these deletes and is
    erased, or it waits. The foreign key of ``citation`` cascades. An erasure that removed
    something appends one audit row without content.
    """
    answers = delete(AnswerRow).where(AnswerRow.tenant_id == tenant, AnswerRow.user_id == user_id)
    ticks = delete(ProgressRow).where(
        ProgressRow.tenant_id == tenant, ProgressRow.user_id == user_id
    )
    options = {"synchronize_session": False}
    erased = [
        len(session.execute(stmt, execution_options=options).scalars().all())
        for stmt in (answers.returning(AnswerRow.id), ticks.returning(ProgressRow.step_key))
    ]
    if not any(erased):
        return False
    _record_action(
        session, tenant=tenant, actor_id=actor_id, action="erase_user_data", target_id=user_id
    )
    return True


class _StoreHost(Protocol):
    """What the mixin needs from its host class: the engine and lazy init."""

    _engine: Engine | None

    def _ensure_initialized(self) -> None: ...


class UserStoreMixin:
    """User and tenant queries; the host class supplies the engine and lazy init."""

    def create_tenant(self: _StoreHost, name: str, tenant_id: str | None = None) -> dict[str, Any]:
        """Create a tenant; returns its record dict."""
        self._ensure_initialized()
        with Session(self._engine) as session:
            tenant = Tenant(id=tenant_id or str(uuid.uuid4()), name=name)
            session.add(tenant)
            session.commit()
            return _tenant_to_dict(tenant)

    def create_user(
        self: _StoreHost,
        *,
        email: str,
        password: str,
        role: str,
        tenant_id: str,
        name: str = "",
    ) -> dict[str, Any]:
        """Create a user with a bcrypt-hashed password; returns its record dict.

        Seed-only: no admin check and no audit. The admin UI uses ``insert_user``
        through ``UserService``.
        """
        self._ensure_initialized()
        with Session(self._engine) as session:
            user = User(
                id=str(uuid.uuid4()),
                tenant_id=tenant_id,
                email=normalise_email(email),
                password_hash=hash_password(password),
                role=role,
                name=name,
                is_active=True,
            )
            session.add(user)
            session.commit()
            return _user_to_dict(user)

    def get_user_by_email(self: _StoreHost, email: str) -> dict[str, Any] | None:
        """Return the user for *email* in the current tenant; ``None`` with no tenant set."""
        self._ensure_initialized()
        stmt = select(User).where(User.email == normalise_email(email))
        with Session(self._engine) as session:
            row = session.execute(stmt).scalar_one_or_none()
            return _user_to_dict(row) if row is not None else None

    def get_login_user(self: _StoreHost, email: str) -> dict[str, Any] | None:
        """Return the login row for *email* across all tenants, or ``None``.

        Calls ``auth_lookup_user`` (needs no tenant). Raises ``OperationalError`` when down.
        """
        self._ensure_initialized()
        with Session(self._engine) as session:
            result = session.execute(_AUTH_LOOKUP_SQL, {"email": normalise_email(email)})
            row = result.mappings().one_or_none()
            return {key: row[key] for key in _LOGIN_KEYS} if row is not None else None

    def bump_session_version(self: _StoreHost, user_id: str) -> None:
        """Add one to the user's ``session_version`` under the current tenant.

        Every cookie signed with the old version stops working (server-side logout).
        """
        self._ensure_initialized()
        stmt = (
            update(User).where(User.id == user_id).values(session_version=User.session_version + 1)
        )
        with Session(self._engine) as session:
            session.execute(stmt)
            session.commit()

    def insert_user(
        self: _StoreHost, *, email: str, password_hash: str, role: str, name: str, actor_id: str
    ) -> UserRecord:
        """Insert an active user in the current tenant; the email is stored as given.

        The acting admin *actor_id* is locked ``FOR SHARE`` in the same transaction.
        Appends a ``create_user`` audit row for it in that transaction.
        Check order: ``PrincipalRequiredError`` with no tenant (before any SQL) or when
        the actor is not an active admin of the tenant (nothing is inserted), then
        ``UserCreateRefusedError`` only for 23505 on ``uq_users_email``. Other errors
        are re-raised unmapped. The transaction rolls back on every error.
        """
        tenant = _require_tenant()
        self._ensure_initialized()
        user = User(id=str(uuid.uuid4()), tenant_id=tenant, email=email, role=role, name=name)
        user.password_hash = password_hash
        user.is_active = True
        try:
            with Session(self._engine) as session, session.begin():
                _lock_actor(session, actor_id, tenant)
                session.add(user)
                session.flush()
                _record_action(
                    session,
                    tenant=tenant,
                    actor_id=actor_id,
                    action="create_user",
                    target_id=user.id,
                )
                record = _user_to_record(user)
        except IntegrityError as exc:
            if _is_duplicate_email(exc):
                raise UserCreateRefusedError("The user cannot be created.") from exc
            raise
        return record

    def list_users(
        self: _StoreHost, *, search: str = "", offset: int = 0, limit: int = 20
    ) -> UserPage:
        """One page of the users of the current tenant ordered by email, with the total.

        One statement reads the rows and the total. An offset past the end returns no
        row, so a second statement then counts. An empty page with no tenant set.
        """
        search = check_user_list_args(search, offset, limit)
        # Reads return empty (no raise): with no tenant, RLS would show no rows anyway.
        tenant = get_current_tenant()
        if not tenant:
            return UserPage((), 0)
        self._ensure_initialized()
        preds = [User.tenant_id == tenant]
        if search:
            preds.append(User.email.icontains(search, autoescape=True))
        stmt = (
            select(User, func.count().over().label("total"))
            .where(*preds)
            .order_by(User.email)
            .offset(offset)
            .limit(limit)
        )
        with Session(self._engine) as session:
            rows = session.execute(stmt).all()
            if rows:
                total = rows[0].total
            elif offset:
                count = select(func.count()).select_from(User).where(*preds)
                total = session.execute(count).scalar_one()
            else:
                total = 0
            return UserPage(tuple(_user_to_record(r.User) for r in rows), int(total))

    def find_user(self: _StoreHost, user_id: str) -> UserRecord | None:
        """User of the current tenant with this id, else ``None``; no SQL without a tenant."""
        tenant = get_current_tenant()
        if not tenant:
            return None
        self._ensure_initialized()
        stmt = select(User).where(User.id == user_id, User.tenant_id == tenant)
        with Session(self._engine) as session:
            row = session.execute(stmt).scalar_one_or_none()
            return _user_to_record(row) if row is not None else None

    def find_active_admin(self: _StoreHost, email: str) -> UserRecord | None:
        """Active admin of the current tenant with exactly *email*, else ``None``.

        Returns ``None`` with no tenant set and runs no SQL.
        """
        # Reads return empty (no raise): with no tenant, RLS would show no rows anyway.
        tenant = get_current_tenant()
        if not tenant:
            return None
        self._ensure_initialized()
        stmt = select(User).where(
            User.tenant_id == tenant, User.role == "admin", User.is_active, User.email == email
        )
        with Session(self._engine) as session:
            row = session.execute(stmt).scalar_one_or_none()
            return _user_to_record(row) if row is not None else None

    def admin_password_hash(self: _StoreHost, user_id: str) -> str | None:
        """Password hash of the active admin *user_id* of the current tenant, else ``None``.

        Only for the step-up check of ``UserService``. ``None`` with no tenant set (no SQL).
        """
        tenant = get_current_tenant()
        if not tenant:
            return None
        self._ensure_initialized()
        stmt = select(User.password_hash).where(
            User.id == user_id, User.tenant_id == tenant, User.role == "admin", User.is_active
        )
        with Session(self._engine) as session:
            return session.execute(stmt).scalar_one_or_none()

    def own_credentials(self: _StoreHost, *, email: str) -> tuple[str, str] | None:
        """(id, password hash) of the active user *email* of the current tenant, else ``None``.

        Only for ``change_own_password``. ``None`` with no tenant set (no SQL).
        """
        tenant = get_current_tenant()
        if not tenant:
            return None
        self._ensure_initialized()
        stmt = select(User.id, User.password_hash).where(
            User.tenant_id == tenant, User.email == email, User.is_active
        )
        with Session(self._engine) as session:
            row = session.execute(stmt).one_or_none()
            return None if row is None else (row.id, row.password_hash)

    def change_own_password(
        self: _StoreHost, *, email: str, old_hash: str, new_hash: str
    ) -> int | None:
        """Replace the hash of the active user *email* while it is still *old_hash*.

        The trigger bumps ``session_version``; the new value is returned. A changed row
        appends a ``reset_password`` audit row whose actor is the target: no admin can
        reset their own password, so the pair means an own change. ``None`` when no row
        matched. ``PrincipalRequiredError`` with no tenant (before any SQL).
        """
        tenant = _require_tenant()
        self._ensure_initialized()
        stmt = (
            update(User)
            .where(
                User.tenant_id == tenant,
                User.email == email,
                User.is_active,
                User.password_hash == old_hash,
            )
            .values(password_hash=new_hash)
            .returning(User.id, User.session_version)
            .execution_options(synchronize_session=False)
        )
        with Session(self._engine) as session, session.begin():
            row = session.execute(stmt).one_or_none()
            if row is None:
                return None
            _record_action(
                session,
                tenant=tenant,
                actor_id=row.id,
                action="reset_password",
                target_id=row.id,
            )
            return int(row.session_version)

    def deactivate_user(self: _StoreHost, user_id: str, *, actor_id: str) -> bool:
        """Deactivate *user_id* in the current tenant in one transaction.

        Check order: ``PrincipalRequiredError`` with no tenant (before any SQL),
        ``UserNotFoundError`` for a missing or foreign id, ``SelfDeactivationError``
        when ``user_id == actor_id``, ``PrincipalRequiredError`` when the actor is not an
        active admin of the tenant, ``LastAdminError`` when the locked active-admin
        set has one row or fewer and holds the target. Returns ``True`` when one row
        changed and ``False`` for an already inactive target. Rolls back on every error.
        A changed row appends a ``deactivate_user`` audit row in the same transaction.
        """
        tenant = _require_tenant()
        self._ensure_initialized()
        with Session(self._engine) as session, session.begin():
            role = _read_target_role(session, user_id, tenant)
            if user_id == actor_id:
                raise SelfDeactivationError("You cannot deactivate your own account.")
            if role == "admin":
                _lock_admins_or_refuse(session, user_id, actor_id, tenant)
            else:
                _lock_actor_and_target(session, user_id, actor_id, tenant)
            changed = _set_active(session, user_id, tenant, False)
            if changed:
                _record_action(
                    session,
                    tenant=tenant,
                    actor_id=actor_id,
                    action="deactivate_user",
                    target_id=user_id,
                )
            return changed

    def activate_user(self: _StoreHost, user_id: str, *, actor_id: str) -> bool:
        """Activate *user_id* in the current tenant in one transaction.

        Check order: ``PrincipalRequiredError`` with no tenant (before any SQL),
        ``UserNotFoundError`` for a missing or foreign id, ``PrincipalRequiredError``
        when the actor is not an active admin of the tenant (actor and target locked
        ``FOR UPDATE`` in one statement ordered by id).
        Returns ``True`` when one row changed and ``False`` for an already active
        target. A changed row appends an ``activate_user`` audit row in the same
        transaction. Rolls back on every error.
        """
        tenant = _require_tenant()
        self._ensure_initialized()
        with Session(self._engine) as session, session.begin():
            _read_target_role(session, user_id, tenant)
            _lock_actor_and_target(session, user_id, actor_id, tenant)
            changed = _set_active(session, user_id, tenant, True)
            if changed:
                _record_action(
                    session,
                    tenant=tenant,
                    actor_id=actor_id,
                    action="activate_user",
                    target_id=user_id,
                )
            return changed

    def reset_password(
        self: _StoreHost, user_id: str, password_hash: str, *, actor_id: str
    ) -> bool:
        """Replace the password hash of *user_id* in the current tenant in one transaction.

        Check order: ``PrincipalRequiredError`` with no tenant (before any SQL),
        ``UserNotFoundError`` for a missing or foreign id, ``SelfPasswordResetError``
        when ``user_id == actor_id``, ``PrincipalRequiredError`` when the actor is not an
        active admin of the tenant (actor and target locked ``FOR UPDATE`` in one
        statement ordered by id). The target may be inactive or an admin. Returns
        ``True`` when the hash changed and ``False`` for the same hash. A changed row
        appends a ``reset_password`` audit row (no secret) in the same transaction.
        Rolls back on every error.
        """
        tenant = _require_tenant()
        self._ensure_initialized()
        with Session(self._engine) as session, session.begin():
            _read_target_role(session, user_id, tenant)
            if user_id == actor_id:
                raise SelfPasswordResetError("You cannot reset your own password.")
            _lock_actor_and_target(session, user_id, actor_id, tenant)
            changed = _set_password_hash(session, user_id, tenant, password_hash)
            if changed:
                _record_action(
                    session,
                    tenant=tenant,
                    actor_id=actor_id,
                    action="reset_password",
                    target_id=user_id,
                )
            return changed

    def set_role(self: _StoreHost, user_id: str, role: str, *, actor_id: str) -> bool:
        """Set the role of an active user in the current tenant in one transaction.

        Check order: ``PrincipalRequiredError`` with no tenant (before any SQL),
        ``UserNotFoundError`` for a missing or foreign id, ``SelfRoleChangeError`` when
        ``user_id == actor_id``, ``PrincipalRequiredError`` when the actor is not an
        active admin, ``LastAdminError`` (admin target: ordered admin lock, or the
        trigger ``trg_users_last_admin``). Returns ``True`` when one row changed;
        an inactive target or an equal role returns ``False``. A changed row appends
        ``promote_user`` (new role admin) or ``demote_user`` in the same transaction.
        """
        tenant = _require_tenant()
        self._ensure_initialized()
        with Session(self._engine) as session, session.begin():
            current = _read_target_role(session, user_id, tenant)
            if user_id == actor_id:
                raise SelfRoleChangeError("You cannot change your own role.")
            if current == "admin":
                _lock_admins_or_refuse(session, user_id, actor_id, tenant)
            else:
                _lock_actor_and_target(session, user_id, actor_id, tenant)
            changed = _update_role(session, user_id, tenant, role)
            if changed:
                _record_action(
                    session,
                    tenant=tenant,
                    actor_id=actor_id,
                    action=role_action(role),
                    target_id=user_id,
                )
            return changed

    def erase_user_data(self: _StoreHost, user_id: str, *, actor_id: str) -> bool:
        """Erase the stored answers, citations and ticks of *user_id* in one transaction.

        Check order: ``PrincipalRequiredError`` with no tenant (before any SQL),
        ``UserNotFoundError`` for a missing or foreign id, ``PrincipalRequiredError`` when
        the actor is not an active admin of the tenant. The target may be inactive, an
        admin or the actor. Returns ``False`` when nothing was stored.
        """
        tenant = _require_tenant()
        self._ensure_initialized()
        with Session(self._engine) as session, session.begin():
            _read_target_role(session, user_id, tenant)
            _lock_actor_and_target(session, user_id, actor_id, tenant)
            return _erase_rows(session, tenant=tenant, user_id=user_id, actor_id=actor_id)

    def erase_own_data(self: _StoreHost, *, email: str) -> bool:
        """Erase the stored data of the active user with exactly *email* in one transaction.

        ``PrincipalRequiredError`` with no tenant (before any SQL) or with no such active
        user in the tenant. Returns ``False`` when nothing was stored.
        """
        tenant = _require_tenant()
        self._ensure_initialized()
        stmt = (
            select(User.id)
            .where(User.tenant_id == tenant, User.email == email, User.is_active)
            .with_for_update()
        )
        with Session(self._engine) as session, session.begin():
            user_id = session.execute(stmt).scalar_one_or_none()
            if user_id is None:
                raise PrincipalRequiredError("The user is not active.")
            return _erase_rows(session, tenant=tenant, user_id=user_id, actor_id=user_id)

    def list_tenants(self: _StoreHost) -> list[dict[str, Any]]:
        """Tenants visible under RLS: the current tenant only, none with no tenant set."""
        self._ensure_initialized()
        with Session(self._engine) as session:
            rows = session.execute(select(Tenant).order_by(Tenant.name)).scalars().all()
            return [_tenant_to_dict(r) for r in rows]

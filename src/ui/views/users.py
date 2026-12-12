"""Users page: an admin lists, creates, activates, deactivates and sets roles of tenant users.

The page is a thin layer over ``UserService``. The tenant comes from the login
context, never from a form field. Every known error maps to a fixed message. Field
reasons are fixed texts from ``core.users.rules`` and never repeat the input. Raw
error text, stack traces, passwords and password hashes are never shown.

Actions run in the script body after ``require_admin``, never in widget
callbacks: Streamlit runs callbacks before the script, so a callback would skip
the auth checks of this rerun.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from typing import Any

import streamlit as st
from redis.exceptions import RedisError

from config.settings import get_settings
from core.security import PrincipalRequiredError
from core.security.actor_throttle import ActorThrottle
from core.security.emails import normalise_email
from core.security.passwords import MAX_PASSWORD_BYTES, MIN_PASSWORD_CHARS
from core.users import (
    LastAdminError,
    SelfDeactivationError,
    SelfRoleChangeError,
    UserCreateRefusedError,
    UserCreateThrottledError,
    UserNotFoundError,
    UserService,
    create_input_problems,
)
from ui.components.auth import get_current_user, get_redis, get_store, require_admin

_log = logging.getLogger(__name__)

EMAIL_KEY = "new_user_email"
NAME_KEY = "new_user_name"
ROLE_KEY = "new_user_role"
INITIAL_CRED_KEY = "new_user_initial_cred"
CLEAR_CRED_KEY = "users_clear_initial_cred"
CLEAR_FORM_KEY = "users_clear_form"
DEFAULT_ROLE = "user"
FLASH_KEY = "users_flash"
PENDING_KEY = "users_pending_action"
ROLES = ("user", "admin")
CREATE_KEY_PREFIX = "user:create:"
RESET_KEY_PREFIX = "user:reset:"
_PASSWORD_HELP = f"At least {MIN_PASSWORD_CHARS} characters and at most {MAX_PASSWORD_BYTES} bytes."
# The commit outcome of a failed action can be unknown: ask for a check first.
_DB_ERROR = (
    "Database error. The action may have succeeded. Check the user list before you try again."
)
# The create limit lives in Redis: when Redis is down, no user is created (fail closed).
_LIMIT_DOWN = "User creation unavailable. Try again later."
_MESSAGES: dict[type[Exception], str] = {
    UserCreateRefusedError: "Cannot create this user.",
    UserCreateThrottledError: "Too many new users in a short time. Try again later.",
    UserNotFoundError: "User not found.",
    SelfDeactivationError: "You cannot deactivate yourself.",
    SelfRoleChangeError: "You cannot change your own role.",
    LastAdminError: "Cannot remove the last admin.",
    PrincipalRequiredError: "Admin role required.",
}
_COLUMNS = ("Email", "Name", "Role", "Status", "", "")
_WIDTHS = (3, 2, 1, 1, 2, 2)


def _service() -> UserService:
    s = get_settings()
    limiter = ActorThrottle(
        get_redis(), s.user_create_max, s.user_create_window_seconds, CREATE_KEY_PREFIX
    )
    reset_limiter = ActorThrottle(
        get_redis(), s.user_create_max, s.user_create_window_seconds, RESET_KEY_PREFIX
    )
    return UserService(get_store(), limiter, reset_limiter)


def _message(exc: Exception) -> str:
    """Return the fixed message for *exc*; any other error logs only its class name."""
    if isinstance(exc, RedisError):
        _log.error("user create throttle unavailable: %s", type(exc).__name__)
        return _LIMIT_DOWN
    for kind, text in _MESSAGES.items():
        if isinstance(exc, kind):
            return text
    _log.error("user admin action failed: %s", type(exc).__name__)
    return _DB_ERROR


def _run(action: Callable[[], object], success: str, *, clears_form: bool = False) -> None:
    """Run one service action, keep its outcome for the next render and rerun.

    Every error becomes a fixed message: raw text and stack traces are never shown
    or logged.
    """
    try:
        action()
    except Exception as exc:
        st.session_state[FLASH_KEY] = ("error", _message(exc))
    else:
        st.session_state[FLASH_KEY] = ("success", success)
        if clears_form:
            st.session_state[CLEAR_FORM_KEY] = True
    st.rerun()


def _show_flash() -> None:
    flash = st.session_state.pop(FLASH_KEY, None)
    if flash is None:
        return
    kind, text = flash
    (st.error if kind == "error" else st.success)(text)


def _reset_form_state() -> None:
    """Before the widgets exist: empty the form after a create, or just the password."""
    if st.session_state.pop(CLEAR_FORM_KEY, False):
        st.session_state[EMAIL_KEY] = ""
        st.session_state[NAME_KEY] = ""
        st.session_state[ROLE_KEY] = DEFAULT_ROLE
        st.session_state[INITIAL_CRED_KEY] = ""
    if st.session_state.pop(CLEAR_CRED_KEY, False):
        st.session_state[INITIAL_CRED_KEY] = ""


def _reject(problems: list[str]) -> None:
    """Show every failed rule on the next run; the service is not called."""
    _log.info("user create refused by page check: %d problems", len(problems))
    st.session_state[FLASH_KEY] = ("error", "\n".join(f"- {p}" for p in problems))
    st.rerun()


def _create_form() -> None:
    """Show the create form; on submit check it, create the user and reset the form."""
    _reset_form_state()
    with st.form("create_user"):
        email = st.text_input("Email", key=EMAIL_KEY)
        name = st.text_input("Name", key=NAME_KEY)
        role = str(st.selectbox("Role", ROLES, key=ROLE_KEY))
        password = st.text_input(
            "Password", type="password", key=INITIAL_CRED_KEY, help=_PASSWORD_HELP
        )
        submitted = st.form_submit_button("Create user")
    if not submitted:
        return
    st.session_state.pop(PENDING_KEY, None)
    st.session_state[CLEAR_CRED_KEY] = True
    email = normalise_email(email)
    problems = create_input_problems(email, password, role, name)
    if problems:
        _reject(problems)
        return
    _run(
        lambda: _service().create_user(email, password, role, name),
        "User created.",
        clears_form=True,
    )


def _panel_text(action: str, email: str, new_role: str) -> str:
    if action == "deactivate":
        return f"Deactivate {email}?"
    return f"Make {email} {'an admin' if new_role == 'admin' else 'a user'}?"


def _run_pending(action: str, user_id: str, new_role: str) -> None:
    if action == "deactivate":
        _run(lambda: _service().deactivate_user(user_id), "User deactivated.")
    else:
        _run(lambda: _service().set_role(user_id, new_role), "Role changed.")


def _confirm_panel(user: Mapping[str, Any], pending: tuple[str, str, str]) -> None:
    """Ask for the second click; the service gets the values held in the pending key."""
    action, user_id, new_role = pending
    st.text(_panel_text(action, str(user["email"]), new_role))
    ok, cancel = st.columns(2)
    if ok.button("Confirm", key=f"confirm_{action}_{user_id}"):
        stored = st.session_state.pop(PENDING_KEY, None)
        if stored is None:
            st.rerun()
            return
        _run_pending(*stored)
    if cancel.button("Cancel", key=f"cancel_{action}_{user_id}"):
        st.session_state.pop(PENDING_KEY, None)
        st.rerun()


def _ask(action: str, user_id: str, new_role: str) -> None:
    st.session_state[PENDING_KEY] = (action, user_id, new_role)
    st.rerun()


def _row(user: Mapping[str, Any], own_id: str) -> None:
    """Show one user from an explicit field list; other fields are never shown."""
    active = bool(user["is_active"])
    user_id = str(user["id"])
    cells = st.columns(_WIDTHS)
    cells[0].text(str(user["email"]))
    cells[1].text(str(user["name"]))
    cells[2].text(str(user["role"]))
    cells[3].text("active" if active else "inactive")
    if not active:
        if cells[4].button("Activate", key=f"activate_{user_id}", width="stretch"):
            st.session_state.pop(PENDING_KEY, None)
            _run(lambda: _service().activate_user(user_id), "User activated.")
        return
    if user_id == own_id:
        cells[4].text("you")
        return
    if cells[4].button("Deactivate", key=f"deactivate_{user_id}", width="stretch"):
        _ask("deactivate", user_id, "")
    is_admin = user["role"] == "admin"
    label = "Make user" if is_admin else "Make admin"
    new_role = "user" if is_admin else "admin"
    if cells[5].button(label, key=f"setrole_{user_id}_{new_role}", width="stretch"):
        _ask("set_role", user_id, new_role)
    pending = _pending()
    if pending is not None and pending[1] == user_id:
        _confirm_panel(user, pending)


def _pending() -> tuple[str, str, str] | None:
    value = st.session_state.get(PENDING_KEY)
    if not (isinstance(value, tuple) and len(value) == 3):
        return None
    action, user_id, new_role = value
    return str(action), str(user_id), str(new_role)


def _drop_stale_pending(users: list[Any], own_id: str) -> None:
    """Drop a pending action whose user is gone, own, inactive or already has the role."""
    if PENDING_KEY not in st.session_state:
        return
    pending = _pending()
    if pending is not None:
        action, user_id, new_role = pending
        target = next((u for u in users if str(u["id"]) == user_id), None)
        if (
            target is not None
            and target["is_active"]
            and user_id != own_id
            and not (action == "set_role" and target["role"] == new_role)
        ):
            return
    st.session_state.pop(PENDING_KEY, None)


def _user_table() -> None:
    own_id = str((get_current_user() or {}).get("id", ""))
    try:
        users = _service().list_users()
    except Exception as exc:
        st.session_state.pop(PENDING_KEY, None)
        st.error(_message(exc))
        return
    _drop_stale_pending(users, own_id)
    for cell, title in zip(st.columns(_WIDTHS), _COLUMNS, strict=True):
        cell.markdown(f"**{title}**" if title else "")
    for user in users:
        _row(user, own_id)


require_admin()
st.title("Users")
_show_flash()
st.subheader("Create a user")
_create_form()
st.subheader("Users of this tenant")
_user_table()

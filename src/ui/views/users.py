"""Users page: an admin manages the users of the tenant and erases their stored data.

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
    SelfPasswordResetError,
    SelfRoleChangeError,
    UserCreateRefusedError,
    UserCreateThrottledError,
    UserNotFoundError,
    UserService,
    create_input_problems,
    password_problems,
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
RESET_CRED_KEY = "users_reset_cred"
CLEAR_RESET_CRED_KEY = "users_clear_reset_cred"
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
    SelfPasswordResetError: "You cannot reset your own password here.",
}
_RESET_DONE = "Password reset. The user must log in again with the new password."
_RESET_MESSAGES: dict[type[Exception], str] = {
    UserCreateRefusedError: "The new password does not meet the rules.",
    UserCreateThrottledError: "Too many password resets in a short time. Try again later.",
    RedisError: "Password reset unavailable. Try again later.",
}
_COLUMNS = ("Email", "Name", "Role", "Status", "", "", "")
_WIDTHS = (4, 3, 2, 2, 3, 3, 3)


def _service() -> UserService:
    s = get_settings()
    limiter = ActorThrottle(
        get_redis(), s.user_create_max, s.user_create_window_seconds, CREATE_KEY_PREFIX
    )
    reset_limiter = ActorThrottle(
        get_redis(), s.user_create_max, s.user_create_window_seconds, RESET_KEY_PREFIX
    )
    return UserService(get_store(), limiter, reset_limiter)


def _message(
    exc: Exception, label: str = "create", messages: Mapping[type[Exception], str] | None = None
) -> str:
    """Return the fixed message for *exc*; any other error logs only its class name.

    Order: Redis errors, the per-action map, the shared map, the database text.
    """
    if isinstance(exc, RedisError):
        _log.error("user %s throttle unavailable: %s", label, type(exc).__name__)
        return (messages or {}).get(RedisError, _LIMIT_DOWN)
    for table in (messages or {}, _MESSAGES):
        for kind, text in table.items():
            if isinstance(exc, kind):
                return text
    _log.error("user admin action failed: %s", type(exc).__name__)
    return _DB_ERROR


def _run(
    action: Callable[[], object],
    success: str,
    *,
    clears_form: bool = False,
    label: str = "create",
    messages: Mapping[type[Exception], str] | None = None,
) -> None:
    """Run one service action, keep its outcome for the next render and rerun.

    Every error becomes a fixed message: raw text and stack traces are never shown
    or logged.
    """
    try:
        action()
    except Exception as exc:
        st.session_state[FLASH_KEY] = ("error", _message(exc, label, messages))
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
    if st.session_state.pop(CLEAR_RESET_CRED_KEY, False):
        st.session_state[RESET_CRED_KEY] = ""


def _reject(problems: list[str], label: str) -> None:
    """Show every failed rule on the next run; the service is not called."""
    _log.info("user %s refused by page check: %d problems", label, len(problems))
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
        _reject(problems, "create")
        return
    _run(
        lambda: _service().create_user(email, password, role, name),
        "User created.",
        clears_form=True,
    )


def _panel_text(action: str, email: str, new_role: str) -> str:
    if action == "deactivate":
        return f"Deactivate {email}?"
    if action == "erase_data":
        return f"Erase all questions, answers and ticked steps of {email}? You cannot undo this."
    return f"Make {email} {'an admin' if new_role == 'admin' else 'a user'}?"


def _run_pending(action: str, user_id: str, new_role: str) -> None:
    if action == "deactivate":
        _run(lambda: _service().deactivate_user(user_id), "User deactivated.")
    elif action == "erase_data":
        _run(lambda: _service().erase_user_data(user_id), "Stored data erased.")
    else:
        _run(lambda: _service().set_role(user_id, new_role), "Role changed.")


def _reset_panel(user: Mapping[str, Any], user_id: str) -> None:
    """Ask for the new password; the pending key never holds it."""
    st.text(f"Set a new password for {user['email']}.")
    with st.form(f"reset_password_form_{user_id}", clear_on_submit=True):
        password = st.text_input(
            "New password", type="password", key=RESET_CRED_KEY, help=_PASSWORD_HELP
        )
        confirmed = st.form_submit_button("Confirm", key=f"confirm_reset_password_{user_id}")
        cancelled = st.form_submit_button("Cancel", key=f"cancel_reset_password_{user_id}")
    if not (confirmed or cancelled):
        return
    st.session_state[CLEAR_RESET_CRED_KEY] = True
    if cancelled:
        st.session_state.pop(PENDING_KEY, None)
        st.rerun()
        return
    _confirm_reset(user_id, password)


def _confirm_reset(user_id: str, password: str) -> None:
    problems = password_problems(password)
    if problems:
        _reject(problems, "reset")
        return
    if st.session_state.pop(PENDING_KEY, None) is None:
        st.rerun()
        return
    _run(
        lambda: _service().reset_password(user_id, password),
        _RESET_DONE,
        label="reset",
        messages=_RESET_MESSAGES,
    )


def _confirm_panel(user: Mapping[str, Any], pending: tuple[str, str, str]) -> None:
    """Ask for the second click; the service gets the values held in the pending key."""
    action, user_id, new_role = pending
    if action == "reset_password":
        _reset_panel(user, user_id)
        return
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
    if user_id == own_id:
        cells[4].text("you")
        return
    if active:
        _active_buttons(cells, user, user_id)
    elif cells[4].button("Activate", key=f"activate_{user_id}", width="stretch"):
        st.session_state.pop(PENDING_KEY, None)
        _run(lambda: _service().activate_user(user_id), "User activated.")
    if cells[6].button("Reset password", key=f"reset_password_{user_id}", width="stretch"):
        _ask("reset_password", user_id, "")
    if cells[6].button("Erase data", key=f"erase_data_{user_id}", width="stretch"):
        _ask("erase_data", user_id, "")
    pending = _pending()
    if pending is not None and pending[1] == user_id:
        _confirm_panel(user, pending)


def _active_buttons(cells: list[Any], user: Mapping[str, Any], user_id: str) -> None:
    if cells[4].button("Deactivate", key=f"deactivate_{user_id}", width="stretch"):
        _ask("deactivate", user_id, "")
    is_admin = user["role"] == "admin"
    label = "Make user" if is_admin else "Make admin"
    new_role = "user" if is_admin else "admin"
    if cells[5].button(label, key=f"setrole_{user_id}_{new_role}", width="stretch"):
        _ask("set_role", user_id, new_role)


def _pending() -> tuple[str, str, str] | None:
    value = st.session_state.get(PENDING_KEY)
    if not (isinstance(value, tuple) and len(value) == 3):
        return None
    action, user_id, new_role = value
    return str(action), str(user_id), str(new_role)


def _still_valid(action: str, new_role: str, target: Mapping[str, Any] | None, other: bool) -> bool:
    if target is None or not other:
        return False
    if action in ("reset_password", "erase_data"):
        return True
    return bool(target["is_active"]) and not (action == "set_role" and target["role"] == new_role)


def _drop_stale_pending(users: list[Any], own_id: str) -> None:
    """Drop a pending action whose user is gone, own, inactive or already has the role.

    A pending reset_password or erase_data is kept for an inactive target and dropped
    only when the target is gone or is the admin's own account.
    """
    if PENDING_KEY not in st.session_state:
        return
    pending = _pending()
    if pending is not None:
        action, user_id, new_role = pending
        target = next((u for u in users if str(u["id"]) == user_id), None)
        if _still_valid(action, new_role, target, user_id != own_id):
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

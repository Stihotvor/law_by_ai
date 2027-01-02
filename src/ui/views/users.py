"""Users page: an admin manages the users of the tenant and erases their stored data.

The page is a thin layer over ``UserService``. The tenant comes from the login
context, never from a form field. Every known error maps to a fixed message. Field
reasons are fixed texts from ``core.users.rules`` and never repeat the input. Raw
error text, stack traces, passwords and password hashes are never shown.

Every action asks for the acting admin's own password (step-up). The service checks
it; the page only refuses an empty field, which does not count as an attempt.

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
from core.users import (
    EMAIL_RULE,
    MAX_USER_OFFSET,
    MAX_USER_SEARCH_CHARS,
    NAME_RULE,
    PASSWORD_RULE,
    ROLE_RULE,
    LastAdminError,
    SelfDeactivationError,
    SelfPasswordResetError,
    SelfRoleChangeError,
    StepUpFailedError,
    StepUpThrottledError,
    UserCreateRefusedError,
    UserCreateThrottledError,
    UserNotFoundError,
    UserPage,
    UserRecord,
    UserSearchError,
    UserService,
    create_input_problems,
    password_problems,
)
from ui.components.auth import (
    STEP_UP_KEY_PREFIX,
    get_current_user,
    get_redis,
    get_store,
    require_admin,
)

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
CLEAR_PANEL_CRED_KEY = "users_clear_panel_cred"
# (field key -> reasons) of the last submit that the page refused, shown below the fields.
FIELD_ERRORS_KEY = "users_field_errors"
# Own password of the acting admin: one field in the create form, one in the confirm panel.
CREATE_OWN_CRED_KEY = "users_create_own_cred"
PANEL_OWN_CRED_KEY = "users_panel_own_cred"
# Users of one page: Streamlit draws every row again on each click.
_PAGE_SIZE = 20
SEARCH_KEY = "users_search"
SEARCH_BOX_KEY = "users_search_box"
PAGE_KEY = "users_page"
OWNER_KEY = "users_list_owner"
_BAD_SEARCH = "Search text is not valid."
_NO_USERS = "No users match."
_NARROW = "Narrow the search to see more users."
_PASSWORD_HELP = f"{PASSWORD_RULE[0].upper()}{PASSWORD_RULE[1:]}."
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
    StepUpFailedError: "Your password is wrong. Nothing was changed.",
    StepUpThrottledError: "Too many password attempts. Nothing was changed. Try again later.",
}
_OWN_REQUIRED = "your own password is required"
_RESET_DONE = "Password reset. The user must log in again with the new password."
_RESET_MESSAGES: dict[type[Exception], str] = {
    UserCreateRefusedError: "The new password does not meet the rules.",
    UserCreateThrottledError: "Too many password resets in a short time. Try again later.",
    RedisError: "Password reset unavailable. Try again later.",
}
_ACTION_MESSAGES: dict[type[Exception], str] = {
    RedisError: "This action is unavailable. Nothing was changed. Try again later.",
}
_SUCCESS = {
    "deactivate": "User deactivated.",
    "activate": "User activated.",
    "set_role": "Role changed.",
    "reset_password": _RESET_DONE,
    "erase_data": "Stored data erased.",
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
    step_up_limiter = ActorThrottle(
        get_redis(), s.login_max_failures, s.login_window_seconds, STEP_UP_KEY_PREFIX
    )
    return UserService(get_store(), limiter, reset_limiter, step_up_limiter)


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
    pending: tuple[str, str, str] | None = None,
    label: str = "create",
    messages: Mapping[type[Exception], str] | None = None,
) -> None:
    """Run one service action, keep its outcome for the next render and rerun.

    Every error becomes a fixed message: raw text and stack traces are never shown
    or logged. A wrong own password puts *pending* back, so the panel stays open.
    """
    try:
        action()
    except Exception as exc:
        text = _message(exc, label, messages)
        if isinstance(exc, StepUpFailedError):
            # The wrong value was the own password: say it below that field.
            field = CREATE_OWN_CRED_KEY if pending is None else PANEL_OWN_CRED_KEY
            st.session_state[FIELD_ERRORS_KEY] = {field: [text]}
            if pending is not None:
                st.session_state[PENDING_KEY] = pending
        else:
            st.session_state[FLASH_KEY] = ("error", text)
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
        st.session_state[CREATE_OWN_CRED_KEY] = ""
    if st.session_state.pop(CLEAR_PANEL_CRED_KEY, False):
        st.session_state[RESET_CRED_KEY] = ""
        st.session_state[PANEL_OWN_CRED_KEY] = ""


def _reject(problems: dict[str, list[str]], label: str) -> None:
    """Show each failed rule at its field on the next run; the service is not called."""
    count = sum(map(len, problems.values()))
    _log.info("user %s refused by page check: %d problems", label, count)
    st.session_state[FIELD_ERRORS_KEY] = {
        field: [f"- {reason}" for reason in reasons] for field, reasons in problems.items()
    }
    st.rerun()


def _field_error(errors: Mapping[str, list[str]], key: str) -> None:
    """Below the field with widget key *key*."""
    if reasons := errors.get(key):
        st.error("\n".join(reasons))


def _own_password(key: str) -> str:
    """Field for the acting admin's own password."""
    return st.text_input(
        "Your password",
        type="password",
        key=key,
        autocomplete="current-password",
        help="Your own password, to confirm this action.",
    )


def _own_password_problems(key: str, own: str) -> dict[str, list[str]]:
    return {} if own else {key: [_OWN_REQUIRED]}


def _create_problems(email: str, password: str, role: str, name: str) -> dict[str, list[str]]:
    """The reasons of ``create_input_problems``, by the field that each one is about."""
    fields = {EMAIL_RULE: EMAIL_KEY, NAME_RULE: NAME_KEY, ROLE_RULE: ROLE_KEY}
    problems: dict[str, list[str]] = {}
    for reason in create_input_problems(email, password, role, name):
        problems.setdefault(fields.get(reason, INITIAL_CRED_KEY), []).append(reason)
    return problems


def _create_form() -> None:
    """Show the create form; on submit check it, create the user and reset the form."""
    _reset_form_state()
    # A panel with the own password shows its errors itself.
    errors: dict[str, list[str]] = {}
    if _pending() is None:
        errors = st.session_state.pop(FIELD_ERRORS_KEY, {})
    with st.form("create_user"):
        email = st.text_input("Email", key=EMAIL_KEY)
        _field_error(errors, EMAIL_KEY)
        name = st.text_input("Name", key=NAME_KEY)
        _field_error(errors, NAME_KEY)
        role = str(st.selectbox("Role", ROLES, key=ROLE_KEY))
        _field_error(errors, ROLE_KEY)
        password = st.text_input(
            "Password", type="password", key=INITIAL_CRED_KEY, help=_PASSWORD_HELP
        )
        _field_error(errors, INITIAL_CRED_KEY)
        own = _own_password(CREATE_OWN_CRED_KEY)
        _field_error(errors, CREATE_OWN_CRED_KEY)
        submitted = st.form_submit_button("Create user", type="primary")
    if not submitted:
        return
    st.session_state.pop(PENDING_KEY, None)
    st.session_state[CLEAR_CRED_KEY] = True
    email = normalise_email(email)
    problems = _create_problems(email, password, role, name)
    problems |= _own_password_problems(CREATE_OWN_CRED_KEY, own)
    if problems:
        _reject(problems, "create")
        return
    _run(
        lambda: _service().create_user(email, password, role, name, admin_password=own),
        "User created.",
        clears_form=True,
    )


def _panel_text(action: str, email: str, new_role: str) -> str:
    if action == "reset_password":
        return f"Set a new password for {email}."
    if action == "set_role":
        return f"Make {email} {'an admin' if new_role == 'admin' else 'a user'}?"
    if action == "erase_data":
        return f"Erase all questions, answers and ticked steps of {email}? You cannot undo this."
    return f"{'Activate' if action == 'activate' else 'Deactivate'} {email}?"


def _call(pending: tuple[str, str, str], password: str, own: str) -> object:
    """Call the service method of the pending action with the step-up password."""
    action, user_id, new_role = pending
    service = _service()
    if action == "deactivate":
        return service.deactivate_user(user_id, admin_password=own)
    if action == "activate":
        return service.activate_user(user_id, admin_password=own)
    if action == "erase_data":
        return service.erase_user_data(user_id, admin_password=own)
    if action == "reset_password":
        return service.reset_password(user_id, password, admin_password=own)
    return service.set_role(user_id, new_role, admin_password=own)


def _confirm_panel(user: Mapping[str, Any], pending: tuple[str, str, str]) -> None:
    """Ask for the own password (and the new one on a reset); the pending key holds neither."""
    action, user_id, new_role = pending
    st.text(_panel_text(action, str(user["email"]), new_role))
    new_value = ""
    errors = st.session_state.pop(FIELD_ERRORS_KEY, {})
    with st.form(f"{action}_form_{user_id}", clear_on_submit=True):
        if action == "reset_password":
            new_value = st.text_input(
                "New password", type="password", key=RESET_CRED_KEY, help=_PASSWORD_HELP
            )
            _field_error(errors, RESET_CRED_KEY)
        own = _own_password(PANEL_OWN_CRED_KEY)
        _field_error(errors, PANEL_OWN_CRED_KEY)
        confirmed = st.form_submit_button("Confirm", key=f"confirm_{action}_{user_id}")
        cancelled = st.form_submit_button("Cancel", key=f"cancel_{action}_{user_id}")
    if not (confirmed or cancelled):
        return
    st.session_state[CLEAR_PANEL_CRED_KEY] = True
    if cancelled:
        st.session_state.pop(PENDING_KEY, None)
        st.rerun()
        return
    _confirm(action, new_value, own)


def _confirm(action: str, password: str, own: str) -> None:
    """Check the fields, then run the action with the values held in the pending key."""
    is_reset = action == "reset_password"
    label = "reset" if is_reset else action
    problems = _own_password_problems(PANEL_OWN_CRED_KEY, own)
    if is_reset and (reasons := password_problems(password)):
        problems[RESET_CRED_KEY] = reasons
    if problems:
        _reject(problems, label)
        return
    stored = st.session_state.pop(PENDING_KEY, None)
    if stored is None:
        st.rerun()
        return
    _run(
        lambda: _call(stored, password, own),
        _SUCCESS[action],
        pending=stored,
        label=label,
        messages=_RESET_MESSAGES if is_reset else _ACTION_MESSAGES,
    )


def _ask(action: str, user_id: str, new_role: str) -> None:
    st.session_state.pop(FIELD_ERRORS_KEY, None)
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
        _ask("activate", user_id, "")
    if cells[6].button("Reset password", key=f"reset_password_{user_id}", width="stretch"):
        _ask("reset_password", user_id, "")
    if cells[6].button("Erase data", key=f"erase_data_{user_id}", type="tertiary", width="stretch"):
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
    if action == "activate":
        return not target["is_active"]
    return bool(target["is_active"]) and not (action == "set_role" and target["role"] == new_role)


def _drop_stale_pending(target: Mapping[str, Any] | None, own_id: str) -> None:
    """Drop a pending action whose user is gone, own, or already in the asked state.

    A pending reset_password or erase_data is kept for an inactive target and dropped
    only when the target is gone or is the admin's own account.
    """
    if PENDING_KEY not in st.session_state:
        return
    pending = _pending()
    if pending is not None:
        action, user_id, new_role = pending
        if _still_valid(action, new_role, target, user_id != own_id):
            return
    st.session_state.pop(PENDING_KEY, None)


def _init_list_state(own_id: str) -> None:
    """Start with the first page; drop the list state that another signed-in admin left."""
    if st.session_state.get(OWNER_KEY, own_id) != own_id:
        for key in (SEARCH_KEY, SEARCH_BOX_KEY, PAGE_KEY, PENDING_KEY):
            st.session_state.pop(key, None)
    st.session_state[OWNER_KEY] = own_id
    st.session_state.setdefault(SEARCH_KEY, "")
    st.session_state.setdefault(PAGE_KEY, 0)


def _search_form() -> None:
    """Show the search field; on submit keep the text and go back to the first page."""
    with st.form("users_search_form"):
        search = st.text_input(
            "Search by email",
            value=st.session_state[SEARCH_KEY],
            max_chars=MAX_USER_SEARCH_CHARS,
            key=SEARCH_BOX_KEY,
        )
        applied = st.form_submit_button("Search")
    if applied:
        st.session_state[SEARCH_KEY] = str(search or "").strip()
        st.session_state[PAGE_KEY] = 0


def _last_page(total: int) -> int:
    return min(max(total - 1, 0), MAX_USER_OFFSET) // _PAGE_SIZE


def _load_page(service: UserService) -> UserPage:
    """Load the current page; when the list got shorter, load the last page instead."""

    def load() -> UserPage:
        return service.list_users(
            search=st.session_state[SEARCH_KEY],
            offset=st.session_state[PAGE_KEY] * _PAGE_SIZE,
            limit=_PAGE_SIZE,
        )

    page = load()
    last = _last_page(page.total)
    if st.session_state[PAGE_KEY] > last:
        st.session_state[PAGE_KEY] = last
        page = load()
    return page


def _pending_target(service: UserService, users: tuple[UserRecord, ...]) -> UserRecord | None:
    """The user of the pending action: from the loaded rows, else by id from the service."""
    pending = _pending()
    if pending is None:
        return None
    on_page = next((u for u in users if str(u["id"]) == pending[1]), None)
    return on_page if on_page is not None else service.find_user(pending[1])


def _show_paging(total: int) -> None:
    page = st.session_state[PAGE_KEY]
    last = _last_page(total)
    previous = st.button("Previous", key="users_prev", disabled=page == 0)
    following = st.button("Next", key="users_next", disabled=page >= last)
    if previous or following:
        # A second click can arrive after the button is disabled.
        st.session_state[PAGE_KEY] = min(max(page + (1 if following else -1), 0), last)
        st.rerun()


def _show_users(page: UserPage, own_id: str) -> None:
    if page.total == 0:
        st.text(_NO_USERS)
        return
    pages = _last_page(page.total) + 1
    st.text(f"Page {st.session_state[PAGE_KEY] + 1} of {pages}. {page.total} users.")
    for cell, title in zip(st.columns(_WIDTHS), _COLUMNS, strict=True):
        cell.markdown(f"**{title}**" if title else "")
    for user in page.rows:
        _row(user, own_id)
    _show_paging(page.total)
    if page.total > pages * _PAGE_SIZE:
        st.text(_NARROW)


def _user_table() -> None:
    own_id = str((get_current_user() or {}).get("id", ""))
    _init_list_state(own_id)
    _search_form()
    page: UserPage | None = None
    try:
        service = _service()
        try:
            page = _load_page(service)
        except UserSearchError:
            st.error(_BAD_SEARCH)
        rows = page.rows if page is not None else ()
        target = _pending_target(service, rows)
    except Exception as exc:
        st.session_state.pop(PENDING_KEY, None)
        st.error(_message(exc))
        return
    _drop_stale_pending(target, own_id)
    pending = _pending()
    if pending is not None and target is not None and target not in rows:
        _confirm_panel(target, pending)
    if page is not None:
        _show_users(page, own_id)


require_admin()
st.title("Users")
_show_flash()
st.subheader("Create a user")
_create_form()
st.subheader("Users of this tenant")
_user_table()

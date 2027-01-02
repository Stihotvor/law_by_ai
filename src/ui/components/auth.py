"""Streamlit auth adapter (ADR-0013): login, logout, signed cookie and the admin guard."""

from __future__ import annotations

import functools
import logging
import time
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any, NoReturn

import jwt
import redis
import streamlit as st
from redis.exceptions import RedisError
from sqlalchemy.exc import SQLAlchemyError

from config.settings import get_settings
from core.security.login_throttle import LoginThrottle, normalise_email
from core.security.passwords import DUMMY_HASH, check_password
from core.security.principal import RequestPrincipal, reset_principal, set_principal
from core.security.rbac import check_privilege_escalation, is_admin, valid_role
from core.security.tenant import reset_current_tenant, set_current_tenant
from plugins.relational_db.postgres import PostgreSQLStore
from storage.git_versions import GitVersionRepository
from tasks.celery_app import queue_document_index
from ui.components.auth_cookie import CookieModel
from ui.components.no_access import render_no_access

_log = logging.getLogger(__name__)

# Session key that holds the signed-in user dict. Only login_form and require_auth
# write it, and only from the database row. Role and tenant never come from form
# fields, query params or the cookie: the cookie names only "<email>|<session_version>".
SESSION_USER_KEY = "user"
# Keys that CookieModel reads: the signed cookie value and the logout flag.
USERNAME_KEY = "username"
LOGOUT_KEY = "logout"
# Unix time when the session claim expires: the cookie expiry, applied to open sessions.
EXPIRES_KEY = "auth_expires"
_PUBLIC_FIELDS = ("id", "tenant_id", "email", "name", "role")
# Session flag set when logout cleared this session but could not revoke other copies.
LOGOUT_WARNING_KEY = "logout_warning"
# Unix times of this session's failed logins (per-session limit against email spraying).
LOGIN_FAILURES_KEY = "login_failures"
# Session key for the cookie operation that waits for the next run ("set" or "delete").
# The component is lost when st.rerun() ends the run that called it, so login and
# logout store the operation here and the next run, which does not rerun, performs it.
COOKIE_PENDING_KEY = "auth_cookie_pending"
# Session key holding the url_path of the page a visitor asked for before login ("" is Home).
RETURN_PAGE_KEY = "auth_return_page"
# Session flag set by logout: the URL keeps the old page, so remember_target stores Home
# ("") instead, until a good login clears the flag.
RETURN_BLOCKED_KEY = "auth_return_blocked"
_LOGIN_FAILED = "Invalid email or password."
# Redis prefix of the own-password attempts: the Users and Account pages guess the same
# password, so they share one counter.
STEP_UP_KEY_PREFIX = "user:stepup:"
_LOGOUT_WARNING = (
    "You are logged out here, but the server could not revoke other copies of your session. "
    "They stay valid until the cookie expires."
)


@st.cache_resource
def _store() -> PostgreSQLStore:
    # Vectors follow the document: a new status after an approval, no vectors after a delete.
    # Versions are read only here: the fetch worker writes them.
    return PostgreSQLStore(
        on_document_deleted=queue_document_index,
        on_document_approved=queue_document_index,
        version_repository=GitVersionRepository(get_settings().document_versions_path),
    )


def get_store() -> PostgreSQLStore:
    """Return the process-wide store shared by the auth adapter and the pages."""
    return _store()


@st.cache_resource
def _redis_client() -> redis.Redis:
    return redis.Redis.from_url(
        get_settings().redis_url, socket_timeout=1, socket_connect_timeout=1
    )


def get_redis() -> redis.Redis:
    """Return the process-wide Redis client shared by the login throttle and the pages."""
    return _redis_client()


def _cookie_sent(name: str) -> bool:
    """Return True when the browser sent the cookie with the page request."""
    return name in st.context.cookies


def _lookup(email: str) -> dict[str, Any] | None:
    """Return the login row; show "Login unavailable" and stop when the database is down."""
    try:
        return _store().get_login_user(email)
    except SQLAlchemyError:
        st.error("Login unavailable. Try again later.")
        st.stop()


def _usable(row: dict[str, Any]) -> bool:
    return bool(row["is_active"]) and valid_role(row["role"])


def _public(row: dict[str, Any]) -> dict[str, Any]:
    return {k: row[k] for k in _PUBLIC_FIELDS}


def _verify(email: str, password: str) -> dict[str, Any] | None:
    """Return the full login row when the password matches an active user with a valid role."""
    row = _lookup(email)
    if row is None:
        check_password(password, DUMMY_HASH)
        return None
    ok = check_password(password, row["password_hash"])
    return row if ok and _usable(row) else None


def authenticate(email: str, password: str) -> dict[str, Any] | None:
    """Return ``{id, tenant_id, email, name, role}`` for valid credentials, else None."""
    row = _verify(email, password)
    return _public(row) if row is not None else None


def _throttle_call[T](call: Callable[[str], T], email: str) -> T:
    """Run one throttle call; show "Login unavailable" and stop when Redis is down."""
    try:
        return call(email)
    except RedisError:
        st.error("Login unavailable. Try again later.")
        st.stop()


def _throttle() -> LoginThrottle:
    s = get_settings()
    return LoginThrottle(
        _redis_client(), s.login_max_failures, s.login_window_seconds, s.login_lockout_seconds
    )


def _session_failures() -> list[float]:
    """Return this session's failure times inside the window (older ones are dropped)."""
    since = time.time() - get_settings().login_window_seconds
    recent = [t for t in st.session_state.get(LOGIN_FAILURES_KEY, []) if t > since]
    st.session_state[LOGIN_FAILURES_KEY] = recent
    return recent


def _safe(email: str) -> str:
    """Return the email for logs: at most 254 chars, control characters escaped."""
    return email[:254].encode("unicode_escape").decode()


# Known limit: is_locked and record_failure are separate Redis calls, so parallel
# requests for one email can exceed max_failures by the number of requests in flight.
def _rejected(email: str) -> bool:
    """Return True when this session or the email is locked; checked before any lookup."""
    locked = len(_session_failures()) >= get_settings().login_max_failures
    if locked or _throttle_call(_throttle().is_locked, email):
        _log.warning("login_rejected_locked email=%s", _safe(email), extra={"email": _safe(email)})
        return True
    return False


def _record_failure(email: str) -> None:
    _session_failures().append(time.time())
    _log.warning("login_failed email=%s", _safe(email), extra={"email": _safe(email)})
    if _throttle_call(_throttle().record_failure, email):
        _log.warning("login_locked email=%s", _safe(email), extra={"email": _safe(email)})


def _attempt(email: str, password: str) -> dict[str, Any] | None:
    """Return the login row, or None after a rejection, a failure or a lock."""
    email = normalise_email(email)
    if _rejected(email):
        return None
    row = _verify(email, password)
    if row is None:
        _record_failure(email)
        return None
    _throttle_call(_throttle().reset, email)
    st.session_state.pop(LOGIN_FAILURES_KEY, None)
    return row


def login_form(cookie: CookieModel) -> None:
    """Show the login form; on success store the user, set the cookie and rerun.

    The session limit and the email lock run before the lookup and bcrypt. Every
    rejection shows the same generic message.
    """
    if st.session_state.pop(LOGOUT_WARNING_KEY, False):
        st.warning(_LOGOUT_WARNING)
    with st.form("login"):
        email = st.text_input("Email", key="login_email")
        password = st.text_input("Password", type="password", key="login_password")
        submitted = st.form_submit_button("Log in", type="primary")
    if not submitted:
        return
    row = _attempt(email, password)
    if row is None:
        st.error(_LOGIN_FAILED)
        return
    st.session_state[SESSION_USER_KEY] = _public(row)
    st.session_state.pop(RETURN_BLOCKED_KEY, None)
    renew_session(row["email"], row["session_version"])


def renew_session(email: str, session_version: int) -> NoReturn:
    """Sign this session in with *session_version*, write the cookie on the next run, rerun."""
    st.session_state[USERNAME_KEY] = f"{email}|{session_version}"
    expiry = timedelta(days=get_settings().auth_cookie_expiry_days)
    st.session_state[EXPIRES_KEY] = (datetime.now() + expiry).timestamp()
    st.session_state[LOGOUT_KEY] = False
    st.session_state[COOKIE_PENDING_KEY] = "set"
    st.rerun()


def _cookie_username(cookie: CookieModel) -> object:
    try:
        token = cookie.get_cookie()
    except jwt.PyJWTError:
        return None
    return token.get("username") if isinstance(token, dict) else None


def _claim(cookie: CookieModel) -> tuple[str, int] | None:
    """Return (email, session_version) from the session, else from the signed cookie.

    A session claim past its expiry returns None, so the caller signs out.
    """
    value = st.session_state.get(USERNAME_KEY)
    if value and st.session_state.get(EXPIRES_KEY, 0) <= datetime.now().timestamp():
        return None
    value = value or _cookie_username(cookie)
    if not isinstance(value, str) or "|" not in value:
        return None
    email, version = value.rsplit("|", 1)
    try:
        return email, int(version)
    except ValueError:
        return None


def _session_user(cookie: CookieModel) -> dict[str, Any] | None:
    claim = _claim(cookie)
    if claim is None:
        return None
    row = _lookup(claim[0])
    if row is None or not _usable(row) or row["session_version"] != claim[1]:
        return None
    return _public(row)


def _run_pending_cookie_op(cookie: CookieModel, allowed: str) -> str | None:
    """Pop the pending cookie op; run it when it equals ``allowed``; return the popped op."""
    op = st.session_state.pop(COOKIE_PENDING_KEY, None)
    if op != allowed:
        return op
    if op == "set":
        cookie.set_cookie()
    elif op == "delete":
        cookie.delete_cookie()
    _log.debug("auth_cookie_op op=%s", op)
    return op


def _sign_out(cookie: CookieModel, cookie_name: str) -> NoReturn:
    """Clear the session, delete a sent cookie once, show the login form and stop."""
    st.session_state.pop(SESSION_USER_KEY, None)
    st.session_state.pop(USERNAME_KEY, None)
    st.session_state.pop(EXPIRES_KEY, None)
    reset_current_tenant()
    reset_principal()
    # The request cookies stay stale until the browser reloads. The logout flag
    # makes the cookie unread from now on, so the delete runs only once. A pending
    # "set" (rejected claim) is popped and dropped here.
    op = _run_pending_cookie_op(cookie, "delete")
    if op == "delete":
        # Drop the old target on purpose: the next anonymous run stores Home again,
        # because RETURN_BLOCKED_KEY is set.
        st.session_state.pop(RETURN_PAGE_KEY, None)
        st.session_state[LOGOUT_KEY] = True
    elif op is None and not st.session_state[LOGOUT_KEY] and _cookie_sent(cookie_name):
        cookie.delete_cookie()
        st.session_state[LOGOUT_KEY] = True
    login_form(cookie)
    st.stop()


def current_user(cookie: CookieModel) -> dict[str, Any] | None:
    """Return the signed-in user read from the database, else None. Never stops, renders nothing."""
    st.session_state.setdefault(LOGOUT_KEY, False)
    return _session_user(cookie)


def login_gate(cookie: CookieModel, cookie_name: str) -> NoReturn:
    """Show the login form for an anonymous visitor and stop the run."""
    st.session_state.setdefault(LOGOUT_KEY, False)
    _sign_out(cookie, cookie_name)


def enter_session(user: dict[str, Any], cookie: CookieModel) -> None:
    """Set the tenant and principal, apply the pending "set" cookie op, show the logout button."""
    st.session_state[SESSION_USER_KEY] = user
    set_current_tenant(user["tenant_id"])
    set_principal(RequestPrincipal(email=user["email"], role=user["role"]))
    _run_pending_cookie_op(cookie, "set")
    logout_button(cookie)


def require_auth() -> dict[str, Any]:
    """Return the signed-in user read from the database, or show the login form and stop."""
    settings = get_settings()
    cookie = CookieModel(
        settings.auth_cookie_name, settings.auth_cookie_key, settings.auth_cookie_expiry_days
    )
    user = current_user(cookie)
    if user is None:
        login_gate(cookie, settings.auth_cookie_name)
    enter_session(user, cookie)
    return user


def remember_target(page: Any) -> None:
    """Store the asked page's url_path once; after a logout store Home, since the URL is stale."""
    if RETURN_PAGE_KEY in st.session_state:
        return
    if st.session_state.get(RETURN_BLOCKED_KEY):
        st.session_state[RETURN_PAGE_KEY] = ""
    elif page.url_path:
        st.session_state[RETURN_PAGE_KEY] = page.url_path


def follow_target(pages: list[Any], current: Any) -> None:
    """Switch to the stored target when it names another page of the list; forget it on arrival.

    The target stays until its page runs: a rerun from the browser can replace the switch,
    and the next run then switches again.

    Call it before ``enter_session``: the switch ends the run, and a cookie component
    of that run would never reach the browser.
    """
    target = st.session_state.get(RETURN_PAGE_KEY)
    if target is None:
        return
    if current.url_path != target:
        for page in pages:
            if page.url_path == target:
                st.switch_page(page)
    st.session_state.pop(RETURN_PAGE_KEY, None)


def get_current_user() -> dict[str, Any] | None:
    """Return the session user dict, or None."""
    user = st.session_state.get(SESSION_USER_KEY)
    return user if isinstance(user, dict) else None


def _revoke(user: dict[str, Any] | None) -> bool:
    """Bump the user's session version; return False when the database refused."""
    if user is None:
        return True
    try:
        _store().bump_session_version(user["id"])
    except SQLAlchemyError:
        return False
    return True


def logout_button(cookie: CookieModel) -> None:
    """Show a sidebar logout button; on click revoke the session, then clear it and the cookie.

    Local logout always happens. When revocation fails, the login form warns that
    other copies of the session stay valid until the cookie expires.
    """
    if not st.sidebar.button("Log out", key="logout_button"):
        return
    revoked = _revoke(get_current_user())
    st.session_state.pop(SESSION_USER_KEY, None)
    st.session_state.pop(USERNAME_KEY, None)
    st.session_state.pop(EXPIRES_KEY, None)
    st.session_state.pop(RETURN_PAGE_KEY, None)
    st.session_state[RETURN_BLOCKED_KEY] = True
    st.session_state[LOGOUT_KEY] = True
    reset_current_tenant()
    reset_principal()
    st.session_state[COOKIE_PENDING_KEY] = "delete"
    if not revoked:
        st.session_state[LOGOUT_WARNING_KEY] = True
    st.rerun()


def current_role() -> str:
    """Return the session user's role, or "" when it is missing or malformed."""
    user = st.session_state.get(SESSION_USER_KEY)
    if not isinstance(user, dict):
        return ""
    role = user.get("role")
    return role if isinstance(role, str) else ""


def require_admin() -> None:
    """Stop the page with the no-access view unless the session user is an admin."""
    if not is_admin(current_role()):
        render_no_access()
        st.stop()


def admin_only[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    """Guard a write function: raise ``PrivilegeEscalationError`` unless the role is admin."""

    @functools.wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        check_privilege_escalation(current_role())
        return func(*args, **kwargs)

    return wrapper

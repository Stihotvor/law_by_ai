"""Account page: a signed-in user changes their own password.

The page is a thin layer over ``change_own_password``, which takes no user id. Every known
error maps to a fixed message; passwords and hashes are never shown.
"""

from __future__ import annotations

import logging
import time

import streamlit as st
from redis.exceptions import RedisError
from streamlit.delta_generator import DeltaGenerator

from config.settings import get_settings
from core.security import PrincipalRequiredError
from core.security.actor_throttle import ActorThrottle
from core.users import (
    PASSWORD_RULE,
    StepUpFailedError,
    StepUpThrottledError,
    change_own_password,
    password_problems,
)
from ui.components.auth import (
    STEP_UP_KEY_PREFIX,
    get_current_user,
    get_redis,
    get_store,
    renew_session,
)
from ui.components.no_access import render_no_access

_log = logging.getLogger(__name__)

# Session key: (user id, time) of the last change. The cookie write reruns the page, so a message
# that is shown only once would disappear at once.
DONE_KEY = "account_password_changed_at"
# Seconds the success message stays; covers the reruns right after the change.
_DONE_SECONDS = 30
# Set after a change: the next run empties the fields before it draws them.
_CLEAR_KEY = "account_clear_fields"
_CURRENT_KEY = "account_current"
_NEW_KEY = "account_new"
_AGAIN_KEY = "account_again"
DONE = "Password changed. Your other sessions are signed out."
_MISMATCH = "The two new passwords differ."
_SAME = "The new password must differ from the current one."
_CURRENT_REQUIRED = "Enter your current password."
_WRONG = "Your current password is wrong. Nothing was changed."
_THROTTLED = "Too many password attempts. Nothing was changed. Try again later."
_SIGN_IN_AGAIN = "Nothing was changed. Sign in again."
_UNAVAILABLE = "Password change unavailable. Nothing was changed. Try again later."
_DB_ERROR = "Database error. The password may have changed. Try to sign in before you try again."
_HELP = f"{PASSWORD_RULE[0].upper()}{PASSWORD_RULE[1:]}."


def _problems(current: str, new: str, again: str) -> dict[str, list[str]]:
    """Return the reasons the form cannot be sent, by field; these are not an attempt."""
    rules = password_problems(new)
    problems: dict[str, list[str]] = {
        _CURRENT_KEY: [] if current else [_CURRENT_REQUIRED],
        _NEW_KEY: [f"{rule[0].upper()}{rule[1:]}." for rule in rules],
        _AGAIN_KEY: [] if new == again else [_MISMATCH],
    }
    if current and new == current and not rules:
        problems[_NEW_KEY].append(_SAME)
    return {key: reasons for key, reasons in problems.items() if reasons}


def _change(current: str, new: str, at_current: DeltaGenerator) -> int | None:
    """Return the new session version, or show why nothing changed and return ``None``."""
    settings = get_settings()
    limiter = ActorThrottle(
        get_redis(), settings.login_max_failures, settings.login_window_seconds, STEP_UP_KEY_PREFIX
    )
    try:
        return change_own_password(get_store(), limiter, current=current, new=new)
    except StepUpFailedError:
        at_current.error(_WRONG)
    except StepUpThrottledError:
        st.error(_THROTTLED)
    except PrincipalRequiredError:
        st.error(_SIGN_IN_AGAIN)
    except RedisError:
        st.error(_UNAVAILABLE)
    except Exception as exc:
        _log.error("own password change failed: %s", type(exc).__name__)
        st.error(_DB_ERROR)
    return None


def main() -> None:
    user = get_current_user()
    if user is None:
        render_no_access()
        return
    st.title("Account")
    st.text(f"Signed in as {user['email']}")
    st.subheader("Change your password")
    banner = st.empty()
    if st.session_state.pop(_CLEAR_KEY, False):
        for key in (_CURRENT_KEY, _NEW_KEY, _AGAIN_KEY):
            st.session_state[key] = ""
    # Typed text stays after an error; each field has a place for its message below it.
    with st.form("change_password"):
        current = st.text_input("Current password", type="password", key=_CURRENT_KEY)
        places = {_CURRENT_KEY: st.empty()}
        new = st.text_input("New password", type="password", key=_NEW_KEY, help=_HELP)
        places[_NEW_KEY] = st.empty()
        again = st.text_input("Repeat the new password", type="password", key=_AGAIN_KEY)
        places[_AGAIN_KEY] = st.empty()
        submitted = st.form_submit_button("Change password", type="primary")
    if not submitted:
        done_for, done_at = st.session_state.get(DONE_KEY, ("", 0.0))
        if done_for == user["id"] and time.time() - done_at < _DONE_SECONDS:
            banner.success(DONE)
        return
    st.session_state.pop(DONE_KEY, None)
    problems = _problems(current, new, again)
    if problems:
        for key, reasons in problems.items():
            places[key].error(" ".join(reasons))
        return
    version = _change(current, new, places[_CURRENT_KEY])
    if version is None:
        return
    st.session_state[DONE_KEY] = (user["id"], time.time())
    st.session_state[_CLEAR_KEY] = True
    renew_session(str(user["email"]), version)


main()

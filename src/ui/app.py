"""App entry point: one ``st.navigation`` call per run, before the login form.

Run order: auth settings, cookie, current user, page list by role, navigation, layout, then
either the login gate (anonymous) or the session setup and the resolved page.
"""

from typing import Literal

import streamlit as st

from config.settings import get_settings
from core.observability.logging_setup import bind_request_id, configure_logging
from core.observability.telemetry import configure_telemetry
from core.security.rbac import is_admin, is_user
from ui.components.auth import (
    CookieModel,
    current_user,
    enter_session,
    follow_target,
    login_gate,
    remember_target,
)
from ui.components.health_status import render_health_status
from ui.components.no_access import HOME_PAGE_KEY, render_no_access
from ui.components.style import apply_style

configure_logging()
bind_request_id()
configure_telemetry()

# No layout here: ``_layout`` sets it once per run, when the page is known.
st.set_page_config(page_title="Law by AI")

# url_path of each page that needs the wide layout; every other page is centered.
_WIDE_PAGES = frozenset({"users", "law-review"})


def _gated(view: str, title: str, url_path: str, *, allowed: bool) -> st.Page:
    """Return the view page, or a hidden no-access page at the same URL when not allowed."""
    if allowed:
        return st.Page(view, title=title, url_path=url_path)
    return st.Page(render_no_access, title=title, url_path=url_path, visibility="hidden")


def _page_list(role: str | None) -> list[st.Page]:
    """Return the pages for *role*; None is anonymous, an unknown role fails closed."""
    anonymous = role is None
    admin = role is not None and is_admin(role)
    reader = admin or (role is not None and is_user(role))
    return [
        st.Page("views/home.py", title="Home", url_path="", default=True),
        _gated("views/search.py", "Search", "search", allowed=anonymous or reader),
        _gated("views/procedures.py", "Procedures", "procedures", allowed=anonymous or reader),
        _gated("views/ask.py", "Ask", "ask", allowed=anonymous or reader),
        _gated("views/law.py", "Law on a date", "law", allowed=anonymous or reader),
        _gated("views/documents.py", "Documents", "documents", allowed=anonymous or reader),
        _gated("views/changes.py", "Changes", "changes", allowed=anonymous or reader),
        _gated("views/account.py", "Account", "account", allowed=anonymous or reader),
        _gated("views/fetch.py", "Fetch a document", "fetch", allowed=anonymous or admin),
        _gated("views/failed_tasks.py", "Failed tasks", "failed-tasks", allowed=anonymous or admin),
        _gated(
            "views/law_review.py",
            "Wordings to review",
            "law-review",
            allowed=anonymous or admin,
        ),
        _gated("views/users.py", "Users", "users", allowed=anonymous or admin),
    ]


def _layout(page: st.Page, *, signed_in: bool) -> Literal["centered", "wide"]:
    """Return the layout of what this run shows; the login form and no-access stay centered."""
    shown = signed_in and page.visibility == "visible"
    return "wide" if shown and page.url_path in _WIDE_PAGES else "centered"


# Read the auth settings first, so a bad value fails at startup.
_settings = get_settings()
_ = (_settings.auth_cookie_key, _settings.auth_cookie_name, _settings.auth_cookie_expiry_days)
_cookie = CookieModel(
    _settings.auth_cookie_name, _settings.auth_cookie_key, _settings.auth_cookie_expiry_days
)
_user = current_user(_cookie)
_pages = _page_list(None if _user is None else str(_user.get("role") or ""))
_page = st.navigation(_pages, position="hidden" if _user is None else "sidebar")
# The only layout call of a run. The browser compares each layout message with a state
# that React updates later, so "centered" then "wide" in one batch leaves "centered".
st.set_page_config(layout=_layout(_page, signed_in=_user is not None))
apply_style()
st.session_state[HOME_PAGE_KEY] = _pages[0]
if _user is None:
    remember_target(_page)
    login_gate(_cookie, _settings.auth_cookie_name)
# The switch ends the run, so it comes before the pending cookie write of enter_session.
follow_target(_pages, _page)
enter_session(_user, _cookie)
render_health_status()
_page.run()

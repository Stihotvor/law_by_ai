"""Six browser flows for authentication against the Docker stack."""

from collections.abc import Callable
from typing import Any

import pytest

from config.settings import Settings

from .helpers import login, wait_cookie_absent, wait_idle

pytestmark = pytest.mark.e2e

COOKIE = Settings().auth_cookie_name
MakeUser = Callable[[str], tuple[str, str]]
Creds = tuple[str, str]
NO_ACCESS = "You do not have access to this page."


def _has_cookie(context: Any) -> bool:
    return any(c["name"] == COOKIE for c in context.cookies())


def _form(page: Any) -> Any:
    return page.get_by_role("button", name="Log in")


def _home(page: Any) -> Any:
    return page.get_by_role("heading", name="Law by AI")


def _logout(page: Any) -> None:
    page.get_by_role("button", name="Log out").click()
    wait_idle(page, _form(page))


def test_login_sets_cookie(page: Any, context: Any, admin_credentials: Creds) -> None:
    page.goto("/")
    wait_idle(page, _form(page))
    login(page, *admin_credentials)
    assert _home(page).is_visible()
    assert _has_cookie(context)


def test_reload_and_deep_link(page: Any, admin_credentials: Creds) -> None:
    login(page, *admin_credentials)
    page.reload()
    wait_idle(page, _home(page))
    assert _form(page).count() == 0
    page.goto("/users")
    wait_idle(page, page.get_by_role("heading", name="Users", exact=True))
    assert _form(page).count() == 0


def test_logout_deletes_cookie(page: Any, context: Any, make_user: MakeUser) -> None:
    login(page, *make_user("user"))
    _logout(page)
    wait_cookie_absent(context, COOKIE)


def test_relogin_in_one_context(page: Any, context: Any, make_user: MakeUser) -> None:
    email, password = make_user("user")
    login(page, email, password)
    _logout(page)
    login(page, email, password)
    assert _home(page).is_visible()
    assert _has_cookie(context)


def test_revocation(
    page: Any, make_user: MakeUser, bump_session_version: Callable[[str], None]
) -> None:
    email, password = make_user("user")
    login(page, email, password)
    bump_session_version(email)
    page.reload()
    wait_idle(page, _form(page))
    assert _home(page).count() == 0


def test_rbac_user_role(page: Any, make_user: MakeUser) -> None:
    login(page, *make_user("user"))
    for name in ("Users", "Fetch a document"):
        assert page.get_by_role("link", name=name, exact=True).count() == 0
    assert page.get_by_role("link", name="Procedures", exact=True).count() == 1
    page.goto("/users")
    wait_idle(page, page.get_by_text(NO_ACCESS))
    assert page.get_by_role("heading", name="Users", exact=True).count() == 0
    assert page.get_by_role("heading", name="Create a user", exact=True).count() == 0


def test_anonymous_page_has_no_page_names_or_toolbar(page: Any) -> None:
    page.goto("/")
    wait_idle(page, _form(page))
    for name in ("Procedures", "Fetch a document", "Users", "Deploy"):
        assert page.get_by_text(name, exact=True).count() == 0


def test_users_link_then_admin_login_lands_on_users(page: Any, admin_credentials: Creds) -> None:
    page.goto("/users")
    wait_idle(page, _form(page))
    page.get_by_label("Email", exact=True).fill(admin_credentials[0])
    page.get_by_label("Password", exact=True).fill(admin_credentials[1])
    _form(page).click()
    wait_idle(page, page.get_by_role("heading", name="Users", exact=True))


def test_user_on_admin_url_sees_no_access(page: Any, make_user: MakeUser) -> None:
    email, password = make_user("user")
    page.goto("/users")
    wait_idle(page, _form(page))
    page.get_by_label("Email", exact=True).fill(email)
    page.get_by_label("Password", exact=True).fill(password)
    _form(page).click()
    wait_idle(page, page.get_by_text(NO_ACCESS))
    assert page.get_by_role("link", name="Home").count() >= 1


def test_sidebar_collapsed_at_375px(page: Any, make_user: MakeUser) -> None:
    page.set_viewport_size({"width": 375, "height": 800})
    login(page, *make_user("user"))
    # Streamlit puts aria-expanded on the expand button, not on the sidebar.
    expand = page.locator('[data-testid="stExpandSidebarButton"]')
    expand.wait_for(state="visible", timeout=15000)
    assert expand.get_attribute("aria-expanded") == "false"

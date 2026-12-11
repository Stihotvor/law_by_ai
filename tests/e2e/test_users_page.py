"""Browser check of the Users page against the Docker stack."""

from collections.abc import Callable
from typing import Any
from uuid import uuid4

import pytest

from .helpers import login, wait_idle

pytestmark = pytest.mark.e2e

MakeUser = Callable[[str], tuple[str, str]]
Creds = tuple[str, str]
NARROW = {"width": 768, "height": 800}
CLIPPED_JS = (
    "el => { const t = el.querySelector('p') ?? el; return t.scrollWidth > t.clientWidth; }"
)
REASON = "email must hold one @"


def _open_users(page: Any, creds: Creds) -> None:
    login(page, *creds)
    page.goto("/users")
    wait_idle(page, page.get_by_role("heading", name="Users", exact=True))


def _row(page: Any, email: str) -> Any:
    """The table row holding *email*; the innermost horizontal block with the text."""
    return page.locator('[data-testid="stHorizontalBlock"]').filter(has_text=email).last


def _deactivate_button(row: Any) -> Any:
    return row.get_by_role("button", name="Deactivate", exact=True)


def _clipped(button: Any) -> bool:
    return bool(button.evaluate(CLIPPED_JS))


def _check_label(page: Any, email: str) -> None:
    button = _deactivate_button(_row(page, email))
    button.wait_for(state="visible")
    assert not _clipped(button)


def test_users_page_label_own_row_and_create_form(
    page: Any, admin_credentials: Creds, make_user: MakeUser
) -> None:
    other, _ = make_user("user")
    _open_users(page, admin_credentials)
    _check_label(page, other)
    page.set_viewport_size(NARROW)
    _check_label(page, other)

    own = _row(page, admin_credentials[0])
    assert _deactivate_button(own).count() == 0
    assert own.get_by_text("you", exact=True).count() == 1

    email = page.get_by_label("Email", exact=True)
    page.get_by_label("Name", exact=True).fill("E2E Name")
    email.fill("abc")
    page.get_by_role("button", name="Create user", exact=True).click()
    wait_idle(page, page.get_by_text(REASON))
    assert page.get_by_label("Email", exact=True).input_value() == "abc"
    assert page.get_by_label("Password", exact=True).input_value() == ""
    assert page.get_by_label("Name", exact=True).input_value() == "E2E Name"

    new_email = f"e2e-new-{uuid4().hex[:8]}@example.com"
    page.get_by_label("Email", exact=True).fill(new_email)
    page.get_by_label("Name", exact=True).fill("E2E New")
    page.get_by_label("Password", exact=True).fill(f"pw-{uuid4().hex}")
    page.get_by_role("button", name="Create user", exact=True).click()
    wait_idle(page, page.get_by_text("User created."))
    for label in ("Email", "Name", "Password"):
        assert page.get_by_label(label, exact=True).input_value() == ""

"""Browser check of the Users page against the Docker stack."""

import re
from collections.abc import Callable
from typing import Any
from uuid import uuid4

import pytest
from playwright.sync_api import expect

from config.settings import Settings
from core.citations import NoReliableAnswer
from core.notices import NOT_LEGAL_ADVICE_NOTICE
from core.security import tenant_context

from .helpers import WAIT_MS, login, wait_idle

pytestmark = pytest.mark.e2e

COOKIE = Settings().auth_cookie_name

MakeUser = Callable[[str], tuple[str, str]]
Creds = tuple[str, str]
NARROW = {"width": 768, "height": 800}
CLIPPED_JS = """el => {
  const t = el.querySelector('p') ?? el;
  if (t.scrollWidth > t.clientWidth) return true;
  const walker = document.createTreeWalker(t, NodeFilter.SHOW_TEXT);
  for (let n = walker.nextNode(); n; n = walker.nextNode()) {
    for (const m of n.textContent.matchAll(/\\S+/g)) {
      const r = document.createRange();
      r.setStart(n, m.index);
      r.setEnd(n, m.index + m[0].length);
      const tops = new Set([...r.getClientRects()].map(c => Math.round(c.top)));
      if (tops.size > 1) return true;
    }
  }
  return false;
}"""
REASON = "email must hold one @"
WIDE = {"width": 1280, "height": 800}
# The rerun after a direct load comes about 0.4 s after the page is ready; 2 s leaves margin.
STABLE_MS = 2000
# Reads the main block width on every frame; resolves when it holds, rejects after the limit.
STABLE_WIDTH_JS = """([stableMs, limitMs]) => new Promise((resolve, reject) => {
  const start = performance.now();
  let width = null;
  let since = start;
  const check = () => {
    const now = performance.now();
    const el = document.querySelector('[data-testid="stMainBlockContainer"]');
    const current = el ? el.getBoundingClientRect().width : null;
    if (current !== width) {
      width = current;
      since = now;
    }
    if (width !== null && now - since >= stableMs) return resolve(width);
    if (now - start > limitMs) return reject(new Error('main block width does not settle'));
    requestAnimationFrame(check);
  };
  check();
})"""
RESET_DONE = "Password reset. The user must log in again with the new password."


def _open_users(page: Any, creds: Creds) -> None:
    login(page, *creds)
    page.wait_for_function("name => document.cookie.includes(name + '=')", arg=COOKIE)
    page.goto("/users")
    wait_idle(page, page.get_by_role("heading", name="Users", exact=True))


def _search(page: Any, text: str) -> None:
    """Apply a search: a tenant with many users shows only the first page of them."""
    page.get_by_label("Search by email", exact=True).fill(text)
    page.get_by_role("button", name="Search", exact=True).click()


def _find(page: Any, email: str) -> None:
    _search(page, email)
    # The old list can hold the row and an old search the text: only the new result has both.
    _row(page, email).wait_for(state="visible", timeout=WAIT_MS)
    wait_idle(page, page.get_by_text("Page 1 of 1. 1 users."))


def _row(page: Any, email: str) -> Any:
    """The table row holding *email*; the innermost horizontal block with the text."""
    return page.locator('[data-testid="stHorizontalBlock"]').filter(has_text=email).last


def _deactivate_button(row: Any) -> Any:
    return row.get_by_role("button", name="Deactivate", exact=True)


def _form(page: Any, button: str) -> Any:
    """The form that holds the submit button *button* (create form or confirm panel)."""
    submit = page.get_by_role("button", name=button, exact=True)
    return page.locator('[data-testid="stForm"]').filter(has=submit)


def _confirm(page: Any, own_password: str) -> None:
    """Type the acting admin's own password in the open panel and press Confirm."""
    form = _form(page, "Confirm")
    form.get_by_label("Your password", exact=True).fill(own_password)
    form.get_by_role("button", name="Confirm", exact=True).click()


def _clipped(button: Any) -> bool:
    return bool(button.evaluate(CLIPPED_JS))


HEADERS = ("Email", "Name", "Role", "Status")


def _check_labels(page: Any, emails: tuple[str, ...]) -> None:
    """No header and no visible button of the given rows is clipped."""
    header = page.locator('[data-testid="stHorizontalBlock"]').filter(has_text="Status").first
    for title in HEADERS:
        cell = header.locator("p").filter(has_text=re.compile(rf"^\s*{title}\s*$")).first
        cell.wait_for(state="visible")
        assert not _clipped(cell), title
    for email in emails:
        buttons = _row(page, email).get_by_role("button")
        buttons.first.wait_for(state="visible")
        for i in range(buttons.count()):
            assert not _clipped(buttons.nth(i)), (email, i)


def test_users_page_label_own_row_and_create_form(
    page: Any, admin_credentials: Creds, make_user: MakeUser, store: Any, admin: Any
) -> None:
    other, _ = make_user("user")
    other_admin, _ = make_user("admin")
    inactive, _ = make_user("user")
    with tenant_context(str(admin["tenant_id"])):
        store.deactivate_user(
            store.list_users(search=inactive).rows[0]["id"],
            actor_id=admin["id"],
        )
    rows = (other, other_admin, inactive)
    _open_users(page, admin_credentials)
    for email in rows:
        page.set_viewport_size(WIDE)
        _find(page, email)
        _check_labels(page, (email,))
        page.set_viewport_size(NARROW)
        _stable_main_width(page)  # the sidebar slides away for about 0.3 s
        _check_labels(page, (email,))

    _find(page, admin_credentials[0])
    own = _row(page, admin_credentials[0])
    assert _deactivate_button(own).count() == 0
    assert own.get_by_text("you", exact=True).count() == 1

    email = page.get_by_label("Email", exact=True)
    page.get_by_label("Name", exact=True).fill("E2E Name")
    email.fill("abc")
    page.get_by_role("button", name="Create user", exact=True).click()
    wait_idle(page, page.get_by_text(REASON))
    expect(page.get_by_label("Email", exact=True)).to_have_value("abc")
    expect(page.get_by_label("Password", exact=True)).to_have_value("")
    expect(page.get_by_label("Name", exact=True)).to_have_value("E2E Name")

    new_email = f"e2e-new-{uuid4().hex[:8]}@example.com"
    page.get_by_label("Email", exact=True).fill(new_email)
    page.get_by_label("Name", exact=True).fill("E2E New")
    page.get_by_label("Password", exact=True).fill(f"pw-{uuid4().hex}")
    page.get_by_label("Your password", exact=True).fill(admin_credentials[1])
    page.get_by_role("button", name="Create user", exact=True).click()
    wait_idle(page, page.get_by_text("User created."))
    for label in ("Email", "Name", "Password", "Your password"):
        expect(page.get_by_label(label, exact=True)).to_have_value("")


def _stable_main_width(page: Any) -> float:
    """Return the width once it holds for STABLE_MS: a rerun after the load can still change it."""
    return float(page.evaluate(STABLE_WIDTH_JS, [STABLE_MS, WAIT_MS]))


def test_sidebar_navigation_resets_layout(page: Any, admin_credentials: Creds) -> None:
    page.set_viewport_size(WIDE)
    _open_users(page, admin_credentials)
    assert _stable_main_width(page) > 900
    page.get_by_role("link", name="Home", exact=True).click()
    wait_idle(page, page.get_by_role("heading", name="Law by AI"))
    assert _stable_main_width(page) < 800


def test_users_page_activate_and_role_change(
    page: Any, admin_credentials: Creds, make_user: MakeUser, store: Any, admin: Any
) -> None:
    inactive, _ = make_user("user")
    with tenant_context(str(admin["tenant_id"])):
        store.deactivate_user(
            store.list_users(search=inactive).rows[0]["id"],
            actor_id=admin["id"],
        )
    other, _ = make_user("user")
    _open_users(page, admin_credentials)
    _find(page, inactive)
    _row(page, inactive).get_by_role("button", name="Activate", exact=True).click()
    wait_idle(page, page.get_by_text(f"Activate {inactive}?"))
    _confirm(page, admin_credentials[1])
    wait_idle(page, page.get_by_text("User activated."))

    _find(page, other)
    _row(page, other).get_by_role("button", name="Make admin", exact=True).click()
    wait_idle(page, page.get_by_text(f"Make {other} an admin?"))
    _confirm(page, admin_credentials[1])
    wait_idle(page, page.get_by_text("Role changed."))


def test_wrong_own_password_blocks_the_action(
    page: Any, admin_credentials: Creds, make_user: MakeUser
) -> None:
    """The user stays active, the panel stays open, and the right password then works."""
    other, _ = make_user("user")
    _open_users(page, admin_credentials)
    _find(page, other)
    _deactivate_button(_row(page, other)).click()
    wait_idle(page, page.get_by_text(f"Deactivate {other}?"))
    _confirm(page, f"wrong-{uuid4().hex}")
    wait_idle(page, page.get_by_text("Your password is wrong. Nothing was changed."))
    expect(_row(page, other).get_by_text("active", exact=True)).to_be_visible()
    own = _form(page, "Confirm").get_by_label("Your password", exact=True)
    expect(own).to_have_value("")

    _confirm(page, admin_credentials[1])
    wait_idle(page, page.get_by_text("User deactivated."))
    expect(_row(page, other).get_by_text("inactive", exact=True)).to_be_visible()


def _try_login(
    browser: Any,
    args: dict[str, Any],
    email: str,
    password: str,
    track_404: Callable[[Any], None],
) -> bool:
    """Log in on a fresh browser context; True when the home heading shows."""
    context = browser.new_context(**args)
    try:
        page = context.new_page()
        track_404(page)
        page.goto("/")
        page.get_by_label("Email", exact=True).fill(email)
        page.get_by_label("Password", exact=True).fill(password)
        page.get_by_role("button", name="Log in", exact=True).click()
        home = page.get_by_role("heading", name="Law by AI")
        failed = page.get_by_text("Invalid email or password.")
        home.or_(failed).first.wait_for(state="visible", timeout=WAIT_MS)
        return home.count() > 0
    finally:
        context.close()


def test_reset_password_flow(
    page: Any,
    browser: Any,
    browser_context_args: dict[str, Any],
    admin_credentials: Creds,
    make_user: MakeUser,
    fail_on_unexpected_404: Callable[[Any], None],
) -> None:
    other, old_password = make_user("user")
    _open_users(page, admin_credentials)
    _find(page, other)
    button = _row(page, other).get_by_role("button", name="Reset password", exact=True)
    button.wait_for(state="visible")
    assert not _clipped(button)
    page.set_viewport_size(NARROW)
    _stable_main_width(page)  # the sidebar slides away for about 0.3 s
    assert not _clipped(button)
    page.set_viewport_size(WIDE)

    button.click()
    wait_idle(page, page.get_by_text(f"Set a new password for {other}."))
    new_password = f"pw-{uuid4().hex}"
    page.get_by_label("New password", exact=True).fill(new_password)
    _confirm(page, admin_credentials[1])
    wait_idle(page, page.get_by_text(RESET_DONE))
    # The field leaves the page shortly after the success text shows.
    page.get_by_label("New password", exact=True).wait_for(state="detached", timeout=WAIT_MS)

    _row(page, other).get_by_role("button", name="Reset password", exact=True).click()
    wait_idle(page, page.get_by_label("New password", exact=True))
    expect(page.get_by_label("New password", exact=True)).to_have_value("")

    assert _try_login(browser, browser_context_args, other, new_password, fail_on_unexpected_404)
    assert not _try_login(
        browser, browser_context_args, other, old_password, fail_on_unexpected_404
    )


def test_admin_erases_the_data_of_a_user(
    page: Any, admin_credentials: Creds, make_user: MakeUser, store: Any, admin: Any
) -> None:
    other, _ = make_user("user")
    answer = NoReliableAnswer((), NOT_LEGAL_ADVICE_NOTICE)
    with tenant_context(str(admin["tenant_id"])):
        other_id = store.list_users(search=other).rows[0]["id"]
        store.answer_store().save(other_id, "a question", answer)
    _open_users(page, admin_credentials)
    _find(page, other)
    _row(page, other).get_by_role("button", name="Erase data", exact=True).click()
    question = f"Erase all questions, answers and ticked steps of {other}? You cannot undo this."
    wait_idle(page, page.get_by_text(question))
    _confirm(page, admin_credentials[1])
    wait_idle(page, page.get_by_text("Stored data erased."))
    with tenant_context(str(admin["tenant_id"])):
        assert store.answer_store().list_for_user(other_id) == []


def test_pending_action_survives_a_page_and_a_search_change(
    page: Any, admin_credentials: Creds, make_user: MakeUser
) -> None:
    """More than one page of users: the panel keeps its user, then acts on that user."""
    emails = [make_user("user")[0] for _ in range(21)]
    other = emails[0]
    _open_users(page, admin_credentials)
    _find(page, other)
    _deactivate_button(_row(page, other)).click()
    question = page.get_by_text(f"Deactivate {other}?")
    wait_idle(page, question)

    _search(page, "e2e-user-")
    wait_idle(page, page.get_by_text(re.compile(r"^Page 1 of (?:[2-9]|[1-9]\d+)\.")))
    page.get_by_role("button", name="Next", exact=True).click()
    wait_idle(page, page.get_by_text(re.compile(r"^Page 2 of ")))
    expect(question).to_be_visible()
    _find(page, emails[1])
    expect(question).to_be_visible()

    _confirm(page, admin_credentials[1])
    wait_idle(page, page.get_by_text("User deactivated."))
    expect(_row(page, emails[1]).get_by_text("active", exact=True)).to_be_visible()
    _find(page, other)
    expect(_row(page, other).get_by_text("inactive", exact=True)).to_be_visible()

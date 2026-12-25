"""Users page: pages of the list, the search by email and a pending action across both."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from unittest.mock import patch

import pytest
from streamlit.testing.v1 import AppTest

from core.users import MAX_USER_OFFSET, StepUpFailedError, UserPage, UserRecord, UserSearchError

PAGE = str(Path(__file__).resolve().parents[3] / "src" / "ui" / "views" / "users.py")
PENDING_KEY = "users_pending_action"
SEARCH_BOX = "users_search_box"
OWN_KEY = "users_panel_own_cred"
OWN_ID = "u-000"
MANY = 300


def _user(number: int) -> UserRecord:
    return {
        "id": f"u-{number:03d}",
        "tenant_id": "t-1",
        "email": f"user{number:03d}@x.com",
        "role": "admin" if number == 0 else "user",
        "name": "N",
        "is_active": True,
    }


@dataclass
class PagedService:
    """Stand-in for ``UserService`` with a paged list."""

    users: list[UserRecord] = field(default_factory=lambda: [_user(n) for n in range(MANY)])
    total: int | None = None
    calls: list[tuple[str, int, int]] = field(default_factory=list)
    lookups: list[str] = field(default_factory=list)
    deactivated: list[str] = field(default_factory=list)
    deactivate_error: Exception | None = None

    def __call__(self, *_: object) -> PagedService:
        return self

    def list_users(self, *, search: str = "", offset: int = 0, limit: int = 20) -> UserPage:
        self.calls.append((search, offset, limit))
        if search == "refused":
            raise UserSearchError("search is not valid")
        found = [u for u in self.users if search in u["email"]]
        total = len(found) if self.total is None else self.total
        return UserPage(tuple(found[offset : offset + limit]), total)

    def find_user(self, user_id: str) -> UserRecord | None:
        self.lookups.append(user_id)
        return next((u for u in self.users if u["id"] == user_id), None)

    def deactivate_user(self, user_id: str, *, admin_password: str) -> bool:
        self.deactivated.append(user_id)
        if self.deactivate_error is not None:
            raise self.deactivate_error
        return True


@pytest.fixture
def service() -> Iterator[PagedService]:
    fake = PagedService()
    with (
        patch("core.users.UserService", fake),
        patch("ui.components.auth._store", lambda: object()),
        patch("ui.components.auth._redis_client", lambda: object()),
    ):
        yield fake


def _page() -> AppTest:
    at = AppTest.from_file(PAGE)
    at.session_state["user"] = {"role": "admin", "id": OWN_ID}
    return at.run()


def _emails(at: AppTest) -> list[str]:
    return [t.value for t in at.text if t.value.endswith("@x.com")]


def _texts(at: AppTest) -> list[str]:
    return [t.value for t in at.text]


def _search(at: AppTest, text: str) -> AppTest:
    at.text_input(key=SEARCH_BOX).input(text)
    next(b for b in at.button if b.label == "Search").click()
    return at.run()


def _press(at: AppTest, key: str) -> AppTest:
    return at.button(key=key).click().run()


def _expected(start: int, end: int) -> list[str]:
    return [_user(n)["email"] for n in range(start, end)]


def test_many_users_load_and_draw_one_page(service: PagedService) -> None:
    at = _page()
    assert not at.exception
    assert service.calls == [("", 0, 20)]
    assert _emails(at) == _expected(0, 20)
    assert "Page 1 of 15. 300 users." in _texts(at)
    assert at.button(key="users_prev").disabled
    assert not at.button(key="users_next").disabled


def test_next_and_previous_move_one_page(service: PagedService) -> None:
    at = _press(_page(), "users_next")
    assert _emails(at) == _expected(20, 40)
    assert "Page 2 of 15. 300 users." in _texts(at)
    at = _press(at, "users_prev")
    assert _emails(at) == _expected(0, 20)


def test_last_page_has_no_next(service: PagedService) -> None:
    del service.users[40:]
    at = _press(_page(), "users_next")
    assert _emails(at) == _expected(20, 40)
    assert at.button(key="users_next").disabled


def test_search_shows_only_matches_and_starts_at_the_first_page(service: PagedService) -> None:
    at = _search(_press(_page(), "users_next"), "  user12  ")
    assert service.calls[-1] == ("user12", 0, 20)
    assert _emails(at) == _expected(120, 130)
    assert "Page 1 of 1. 10 users." in _texts(at)
    assert _press(at, "deactivate_u-125").text_input(key=SEARCH_BOX).value == "  user12  "


def test_search_box_keeps_the_applied_search_after_another_page(service: PagedService) -> None:
    """Streamlit drops the state of a widget that is not drawn on another page."""
    at = _search(_page(), "user12")
    fresh = AppTest.from_file(PAGE)
    for key in ("user", "users_search", "users_page", "users_list_owner"):
        fresh.session_state[key] = at.session_state[key]
    fresh = fresh.run()
    assert fresh.text_input(key=SEARCH_BOX).value == "user12"
    assert _emails(fresh) == _expected(120, 130)


def test_page_without_rows_keeps_the_paging_when_users_exist(service: PagedService) -> None:
    """The list got shorter between the count and the second read."""
    del service.users[:]
    service.total = 25
    at = _page()
    assert "No users match." not in _texts(at)
    assert not at.button(key="users_next").disabled


def test_search_without_a_match_says_so(service: PagedService) -> None:
    at = _search(_page(), "nobody")
    assert _emails(at) == []
    assert "No users match." in _texts(at)
    assert not [b for b in at.button if b.key in ("users_prev", "users_next")]


def test_shorter_list_goes_back_to_the_last_page(service: PagedService) -> None:
    at = _page()
    for _ in range(3):
        at = _press(at, "users_next")
    del service.users[30:]
    at = at.run()
    assert _emails(at) == _expected(20, 30)
    assert "Page 2 of 2. 30 users." in _texts(at)


def test_list_over_the_largest_offset_asks_for_a_narrower_search(service: PagedService) -> None:
    service.total = MAX_USER_OFFSET + 21
    at = _page()
    assert "Narrow the search to see more users." in _texts(at)
    service.total = MAX_USER_OFFSET + 20
    assert "Narrow the search to see more users." not in _texts(at.run())


# --- pending action ----------------------------------------------------------------


def _confirm(at: AppTest, user_id: str) -> AppTest:
    at.text_input(key=OWN_KEY).input("own-admin-pass-1")
    return _press(at, f"confirm_deactivate_{user_id}")


@pytest.mark.parametrize("change", ["page", "search"])
def test_pending_action_keeps_its_user(service: PagedService, change: str) -> None:
    at = _press(_page(), "deactivate_u-005")
    assert service.lookups == []  # the user is on the page: no extra read
    at = _press(at, "users_next") if change == "page" else _search(at, "user299")
    assert "user005@x.com" not in _emails(at)
    assert _texts(at).count("Deactivate user005@x.com?") == 1
    at = _confirm(at, "u-005")
    assert not at.exception
    assert service.deactivated == ["u-005"]
    assert [s.value for s in at.success] == ["User deactivated."]
    assert PENDING_KEY not in at.session_state


def test_wrong_password_keeps_the_panel_of_a_user_off_the_page(service: PagedService) -> None:
    service.deactivate_error = StepUpFailedError("wrong")
    at = _press(_press(_page(), "deactivate_u-005"), "users_next")
    at = _confirm(at, "u-005")
    assert [e.value for e in at.error] == ["Your password is wrong. Nothing was changed."]
    assert "Deactivate user005@x.com?" in _texts(at)


def test_pending_action_off_the_page_can_be_cancelled(service: PagedService) -> None:
    at = _press(_press(_page(), "deactivate_u-005"), "users_next")
    at = _press(at, "cancel_deactivate_u-005")
    assert service.deactivated == []
    assert "Deactivate user005@x.com?" not in _texts(at)


@pytest.mark.parametrize("change", ["gone", "inactive"])
def test_stale_pending_action_off_the_page_is_dropped(service: PagedService, change: str) -> None:
    at = _press(_press(_page(), "deactivate_u-005"), "users_next")
    if change == "gone":
        del service.users[5]
    else:
        service.users[5]["is_active"] = False
    at = at.run()
    assert PENDING_KEY not in at.session_state
    assert "Deactivate user005@x.com?" not in _texts(at)


def test_refused_search_shows_a_fixed_text_and_keeps_the_pending_action(
    service: PagedService,
) -> None:
    at = _search(_press(_page(), "deactivate_u-005"), "refused")
    assert [e.value for e in at.error] == ["Search text is not valid."]
    assert _emails(at) == []
    assert "Deactivate user005@x.com?" in _texts(at)
    assert _emails(_search(at, "user007")) == _expected(7, 8)


def test_another_signed_in_admin_starts_with_a_clean_list(service: PagedService) -> None:
    at = _search(_press(_page(), "deactivate_u-005"), "user1")
    at.session_state["user"] = {"role": "admin", "id": "u-001"}
    at = at.run()
    assert service.calls[-1] == ("", 0, 20)
    assert at.text_input(key=SEARCH_BOX).value == ""
    assert PENDING_KEY not in at.session_state

"""Changes page: list, paging, versions, diff, fixed error texts and no write call.

No database and no git. The store is faked one level down (``ui.components.auth._store``).
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from redis.exceptions import ConnectionError as RedisConnectionError
from streamlit.testing.v1 import AppTest

from core.document_versions import (
    ChangePage,
    DocumentChange,
    DocumentDiff,
    DocumentVersion,
    VersionNotFoundError,
    VersionStoreError,
)
from core.law_versions.build import ArticleVersion, Status
from ui.components.no_access import NO_ACCESS_MESSAGE

PAGE = str(Path(__file__).resolve().parents[3] / "src" / "ui" / "views" / "changes.py")
WHEN = datetime(2026, 1, 2, 3, 4, tzinfo=UTC)
# AppTest limit per run: the default 3 s is too short on a loaded machine (parallel gate).
_RUN_TIMEOUT = 30
UNREADABLE = "Changes cannot be read now."
NOT_FOUND = "This document or version does not exist any more."
FIRST_ONLY = "This is the first version. There is no older text to compare."
SHORTENED = "The difference is too long. Only the first part is shown."
SECRET = "secret-sql http://internal"  # noqa: S105
MARKUP = "**bold** <script>"


def _change(number: int, title: str = "Act", shared: bool = True) -> DocumentChange:
    return DocumentChange("id1", title, "src-a", shared, number, WHEN)


def _version(number: int) -> DocumentVersion:
    return DocumentVersion(number, "0" * 64, "a" * 40, WHEN)


@dataclass
class Env:
    """Fake store and version store in one; records every call."""

    changes: ChangePage = field(default_factory=lambda: ChangePage((_change(2), _change(1)), False))
    versions: list[DocumentVersion] = field(default_factory=lambda: [_version(2), _version(1)])
    text: str = "@@ -1 +1 @@\n-old\n+new"
    truncated: bool = False
    error: Exception | None = None
    diff_error: Exception | None = None
    tenant: str | None = "tenant-a"
    allowed: bool = True
    redis_error: Exception | None = None
    calls: list[tuple[Any, ...]] = field(default_factory=list)
    links: list[Any] = field(default_factory=list)
    sources: list[str] = field(default_factory=lambda: ["eli", "s3"])
    filters: list[tuple[str | None, str | None]] = field(default_factory=list)
    law_rows: list[ArticleVersion] = field(default_factory=list[ArticleVersion])
    approved_only: list[bool] = field(default_factory=list[bool])

    def law_version_store(self) -> Env:
        return self

    def loaded(self) -> list[tuple[str, str, date]]:
        return [("DU/1964/93", "Civil Code", date(2024, 1, 1))] if self.law_rows else []

    def build(self, law_key: str) -> tuple[list[ArticleVersion], date] | None:
        self.calls.append(("build", law_key))
        return (self.law_rows, date(2024, 1, 1))

    def version_store(self) -> Env:
        return self

    def list_document_sources(self, *, approved_only: bool) -> list[str]:
        self.approved_only.append(approved_only)
        return self.sources

    def list_changes(
        self,
        *,
        offset: int,
        limit: int,
        source: str | None = None,
        area: str | None = None,
        approved_only: bool,
    ) -> ChangePage:
        self.approved_only.append(approved_only)
        self.calls.append(("changes", offset, limit))
        self.filters.append((source, area))
        if self.error is not None:
            raise self.error
        return self.changes

    def list_versions(self, document_id: str, *, approved_only: bool) -> list[DocumentVersion]:
        self.approved_only.append(approved_only)
        self.calls.append(("versions", document_id))
        return self.versions

    def diff(self, document_id: str, old: int, new: int, *, approved_only: bool) -> DocumentDiff:
        self.approved_only.append(approved_only)
        self.calls.append(("diff", document_id, old, new))
        if self.diff_error is not None:
            raise self.diff_error
        return DocumentDiff(_version(old), _version(new), self.text, self.truncated)

    def hit(self, actor_id: str) -> bool:
        self.calls.append(("hit", actor_id))
        if self.redis_error is not None:
            raise self.redis_error
        return self.allowed

    def diffs(self) -> list[tuple[Any, ...]]:
        return [c[1:] for c in self.calls if c[0] == "diff"]


@pytest.fixture
def env() -> Iterator[Env]:
    state = Env()
    with (
        patch("ui.components.auth._store", lambda: state),
        patch("ui.components.auth._redis_client", lambda: object()),
        patch("core.security.tenant.get_current_tenant", lambda: state.tenant),
        patch("streamlit.page_link", lambda *a, **k: state.links.append((a, k))),
        patch("core.security.actor_throttle.ActorThrottle", lambda *a, **k: state),
    ):
        yield state


def _page(user_id: str | None = "u1", role: str = "user") -> AppTest:
    at = AppTest.from_file(PAGE, default_timeout=_RUN_TIMEOUT)
    if user_id is not None:
        at.session_state["user"] = {"id": user_id, "role": role, "email": "u@x.com"}
    at.run()
    assert not at.exception
    return at


def _click(at: AppTest, key: str) -> AppTest:
    at.button(key=key).click()
    at.run()
    assert not at.exception
    return at


def _texts(at: AppTest) -> list[str]:
    return [t.value for t in at.text]


def _errors(at: AppTest) -> list[str]:
    return [e.value for e in at.error]


def _marked(at: AppTest) -> list[str]:
    """The comparisons on the page, as HTML."""
    return [e.proto.body for e in at.get("html") if "lbai-diff" in e.proto.body]


def _keys(at: AppTest) -> set[str]:
    return {str(b.key) for b in at.button}


def test_list_shows_a_badge_for_each_change(env: Env) -> None:
    env.changes = ChangePage((_change(2, MARKUP), _change(1, shared=False)), False)
    at = _page()
    assert _texts(at) == [
        MARKUP,
        "Version 2 | 2026-01-02 03:04 UTC | src-a | Shared",
        "Act",
        "Version 1 | 2026-01-02 03:04 UTC | src-a | Tenant",
    ]
    badges = [m.value for m in at.markdown]
    assert ["Updated" in badges[0], "New" in badges[1], len(badges)] == [True, True, 2]
    assert ("changes", 0, 10) in env.calls
    assert _keys(at) == {"changes_open_id1_2", "changes_open_id1_1"}


def test_empty_list(env: Env) -> None:
    env.changes = ChangePage((), False)
    assert _texts(_page()) == ["No changes yet."]


def test_paging(env: Env) -> None:
    env.changes = ChangePage((_change(1),), True)
    at = _page()
    assert at.button(key="changes_newer").disabled
    at = _click(at, "changes_older")
    assert ("changes", 10, 10) in env.calls
    env.changes = ChangePage((), False)
    at = _click(at, "changes_older")
    assert at.button(key="changes_older").disabled
    env.calls.clear()
    _click(at, "changes_newer")
    assert ("changes", 10, 10) in env.calls


def test_paging_stops_at_the_largest_offset(env: Env) -> None:
    env.changes = ChangePage((_change(1),), True)
    at = _page()
    at.session_state["changes_page"] = 1000
    at.run()
    assert ("changes", 10_000, 10) in env.calls
    assert at.button(key="changes_older").disabled


def test_open_shows_timeline_and_diff_then_back(env: Env) -> None:
    env.versions = [_version(n) for n in (3, 2, 1)]
    at = _click(_page(), "changes_open_id1_2")
    assert env.diffs() == [("id1", 1, 2)]
    assert _texts(at) == ["Act"] + [f"Version {n} | 2026-01-02 03:04 UTC" for n in (3, 2, 1)]
    (marked,) = _marked(at)
    assert "<del>old</del>" in marked
    assert "<ins>new</ins>" in marked
    (side,) = _marked(at.toggle(key="changes_side").set_value(True).run())
    assert "<div>Version 1</div><div>Version 2</div>" in side
    at = _click(at, "changes_back")
    assert "changes_open_id1_2" in _keys(at)


def test_select_two_versions(env: Env) -> None:
    env.versions = [_version(n) for n in range(6, 0, -1)]
    at = _click(_page(), "changes_open_id1_2")
    at.selectbox(key="changes_new").select(5).run()
    assert env.diffs()[-1] == ("id1", 1, 5)
    at.selectbox(key="changes_old").select(5).run()
    assert "Select two different versions." in _texts(at)
    assert not _marked(at)


def test_first_version_has_no_diff(env: Env) -> None:
    assert FIRST_ONLY in _texts(_click(_page(), "changes_open_id1_1"))
    env.versions = [_version(1)]
    at = _click(_page(), "changes_open_id1_1")
    assert FIRST_ONLY in _texts(at)
    assert len(at.selectbox) == 0
    assert env.diffs() == []


def test_a_version_out_of_the_list_falls_back_to_the_newest_two(env: Env) -> None:
    env.versions = [_version(9), _version(8)]
    _click(_page(), "changes_open_id1_2")
    assert env.diffs() == [("id1", 8, 9)]


def test_same_text(env: Env) -> None:
    env.text = ""
    at = _click(_page(), "changes_open_id1_2")
    assert "The texts of these versions are the same." in _texts(at)


@pytest.mark.parametrize(
    ("text", "shown", "note"),
    [
        ("@@\n+" + "a" * 99_995 + "\n+tail", "+" + "a" * 99_995, True),
        ("@@\n+" + "a" * 100_010, "+" + "a" * 99_996, True),
        ("@@\n+" + "a" * 99_996, "+" + "a" * 99_996, False),
    ],
)
def test_long_diff_is_cut_at_a_line(env: Env, text: str, shown: str, note: bool) -> None:
    env.text = text
    at = _click(_page(), "changes_open_id1_2")
    (marked,) = _marked(at)
    added = marked.partition("<ins>")[2].partition("</ins>")[0]
    assert added == shown[1:]
    assert (SHORTENED in _texts(at)) is note


def test_diff_cut_by_the_store_has_a_note(env: Env) -> None:
    env.truncated = True
    assert SHORTENED in _texts(_click(_page(), "changes_open_id1_2"))


def test_document_or_version_gone(env: Env) -> None:
    env.diff_error = VersionNotFoundError(SECRET)
    assert _errors(_click(_page(), "changes_open_id1_2")) == [NOT_FOUND]
    env.versions = []
    assert _errors(_click(_page(), "changes_open_id1_2")) == [NOT_FOUND]


def test_failures_show_one_text_and_log_the_class_only(
    env: Env, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    env.diff_error = VersionStoreError(SECRET)
    assert _errors(_click(_page(), "changes_open_id1_2")) == [UNREADABLE]
    env.error = RuntimeError(SECRET)
    assert _errors(_page()) == [UNREADABLE]
    assert "VersionStoreError" in caplog.text
    assert SECRET not in caplog.text


def test_throttle(env: Env) -> None:
    env.allowed = False
    assert _errors(_page()) == ["Too many requests in a short time. Try again later."]
    env.redis_error = RedisConnectionError(SECRET)
    assert _errors(_page()) == ["Changes unavailable. Try again later."]
    assert {c[0] for c in env.calls} == {"hit"}


@pytest.mark.parametrize(
    "name", ["DOCUMENTS_SEARCH_THROTTLE_MAX_HITS", "DOCUMENTS_SEARCH_THROTTLE_WINDOW_S"]
)
@pytest.mark.parametrize("value", ["abc", "0", ""])
def test_malformed_throttle_setting_fails_closed(
    env: Env,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    name: str,
    value: str,
) -> None:
    monkeypatch.setenv(name, value)
    with caplog.at_level(logging.ERROR):
        at = _page()
    assert not at.exception
    assert _errors(at) == ["Changes unavailable. Try again later."]
    assert env.calls == []
    assert "changes page failed: ValueError" in caplog.text


def test_no_session_and_no_tenant_read_nothing(env: Env) -> None:
    assert len(_page(None).title) == 0
    env.tenant = None
    at = _page()
    assert [w.value for w in at.warning] == [NO_ACCESS_MESSAGE]
    assert len(env.links) == 1
    assert env.calls == []


def test_another_user_starts_at_the_list(env: Env) -> None:
    at = _click(_page(), "changes_open_id1_2")
    at.session_state["user"] = {"id": "u2", "role": "user", "email": "v@x.com"}
    at.run()
    assert "changes_open_id1_2" in _keys(at)


def _law_row(article: str, text: str, start: int, end: int | None) -> ArticleVersion:
    return ArticleVersion(
        article,
        0 if end else 1,
        date(start, 1, 1),
        date(end, 1, 1) if end else None,
        text,
        Status.VERIFIED,
    )


def _compare_law(
    env: Env, start: date | None, end: date | None, rows: list[ArticleVersion] | None = None
) -> AppTest:
    env.law_rows = rows or [
        _law_row("1", MARKUP, 2020, 2022),
        _law_row("1", "new wording", 2022, None),
    ]
    at = _page()
    at.date_input[0].set_value(start)
    at.date_input[1].set_value(end)
    next(b for b in at.button if b.label == "Compare").click()
    at.run()
    assert not at.exception
    return at


def test_law_lists_a_changed_article_and_opens_its_diff(env: Env) -> None:
    at = _compare_law(env, date(2021, 1, 1), date(2023, 1, 1))

    assert "Kodeks cywilny" in _texts(at)
    assert [e.label for e in at.expander] == ["Changed (1)"]
    at = _click(at, "changes_article_1")
    (marked,) = _marked(at)
    assert MARKUP not in marked
    assert "<del>**bold** &lt;script&gt;</del>" in marked
    assert "<ins>new wording</ins>" in marked


@pytest.mark.parametrize(
    "rows",
    [
        # The first wording ends and nothing says when it really did.
        [_law_row("1", "old", 2020, 2022)],
        [
            ArticleVersion("1", 0, date(2020, 1, 1), None, None, Status.REVIEW),
        ],
    ],
    ids=["unknown-end", "textless-review"],
)
def test_law_dialog_does_not_claim_an_uncertain_wording(
    env: Env, rows: list[ArticleVersion]
) -> None:
    at = _compare_law(env, date(2021, 1, 1), date(2023, 1, 1), rows)

    assert [e.label for e in at.expander] == ["Cannot be told (1)"]
    at = _click(at, "changes_article_1")
    assert any(w.value.startswith("These are the recorded texts.") for w in at.warning)
    assert not any("no wording" in t for t in _texts(at))


def test_law_says_when_nothing_differs(env: Env) -> None:
    at = _compare_law(env, date(2022, 1, 1), date(2023, 1, 1))

    assert any(t.startswith("No certain difference") for t in _texts(at))
    assert not at.expander


def test_law_refuses_days_outside_the_history(env: Env) -> None:
    at = _compare_law(env, date(2019, 1, 1), date(2023, 1, 1))

    assert _errors(at) == [
        "Choose two different days from 2020-01-01 to 2024-01-01, the earlier one first."
    ]
    assert not at.expander


def test_law_needs_two_days(env: Env) -> None:
    at = _compare_law(env, None, date(2023, 1, 1))

    assert _errors(at) == ["Enter the two dates."]
    assert not [c for c in env.calls if c[0] == "build"]


def test_law_tab_without_a_loaded_law(env: Env) -> None:
    assert "No law texts with dates are stored yet." in [c.value for c in _page().caption]


def _choose(at: AppTest, key: str, value: str) -> AppTest:
    at.selectbox(key=key).select(value)
    at.run()
    assert not at.exception
    return at


def test_no_filter_is_set_at_first(env: Env) -> None:
    _page()

    assert env.filters == [(None, None)]


def test_filters_combine_and_go_back_to_page_one(env: Env) -> None:
    at = _page()
    at.session_state["changes_page"] = 2

    _choose(at, "changes_source_box", "eli")

    assert env.filters[-1] == ("eli", None)
    assert env.calls[-1] == ("changes", 0, 10)

    at.session_state["changes_page"] = 1
    _choose(at, "changes_area_box", "taxes")

    assert env.filters[-1] == ("eli", "taxes")
    assert env.calls[-1] == ("changes", 0, 10)


def test_filters_survive_opening_a_document(env: Env) -> None:
    at = _choose(_choose(_page(), "changes_source_box", "eli"), "changes_area_box", "taxes")

    at = _click(_click(at, "changes_open_id1_2"), "changes_back")

    assert env.filters[-1] == ("eli", "taxes")
    assert at.selectbox(key="changes_source_box").value == "eli"
    assert at.selectbox(key="changes_area_box").value == "taxes"


def test_empty_filtered_list_says_so(env: Env) -> None:
    env.changes = ChangePage((), False)
    at = _page()
    assert "No changes yet." in _texts(at)

    _choose(at, "changes_area_box", "family")

    assert "No changes match these filters." in _texts(at)


def test_a_vanished_source_goes_back_to_all(env: Env) -> None:
    at = _choose(_page(), "changes_source_box", "s3")
    at.session_state["changes_page"] = 1
    env.sources = ["eli"]

    at.run()

    assert not at.exception
    assert env.filters[-1] == (None, None)
    assert env.calls[-1] == ("changes", 0, 10)


@pytest.mark.parametrize(("role", "approved_only"), [("user", True), ("admin", False)])
def test_only_an_admin_reads_documents_that_wait_for_review(
    env: Env, role: str, approved_only: bool
) -> None:
    at = _page(role=role)
    at.button[0].click()  # open the first change: its versions and the difference
    at.run()
    assert not at.exception
    assert env.diffs()
    # Sources, list, versions and difference all ask with the same rule.
    assert len(env.approved_only) >= 4
    assert set(env.approved_only) == {approved_only}


def test_a_document_that_went_back_to_review_shows_no_title(env: Env) -> None:
    env.versions = []  # what the store gives a user for a document that waits for review
    at = AppTest.from_file(PAGE, default_timeout=_RUN_TIMEOUT)
    at.session_state["user"] = {"id": "u1", "role": "user", "email": "u@x.com"}
    at.session_state["changes_user"] = "u1"
    at.session_state["changes_selected"] = {"id": "d1", "title": "Waiting act"}
    at.run()
    assert not at.exception
    assert "Waiting act" not in [t.value for t in at.text]
    assert at.error


@pytest.mark.parametrize(
    ("start", "end", "field"),
    [(None, date(2023, 1, 1), "From date"), (date(2023, 1, 1), None, "To date")],
)
def test_law_names_the_missing_day_at_its_box(
    env: Env, start: date | None, end: date | None, field: str
) -> None:
    at = _compare_law(env, start, end)

    order = [getattr(n, "label", getattr(n, "value", None)) for n in at.main]
    assert order[order.index("Enter the two dates.") - 1] == field

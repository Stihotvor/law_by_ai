"""Documents page, list part: list, filters, paging, narrow hint, errors and tenant.

No database. The store is faked one level down (``ui.components.auth._store``) and the
tenant comes from a patched ``get_current_tenant``. The page is not in the navigation
yet, so it runs by ``AppTest.from_file``.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from redis.exceptions import ConnectionError as RedisConnectionError
from streamlit.testing.v1 import AppTest

from core.content_hash import text_digest
from core.document_links import LinkQueue, RelatedLaw, RelatedLaws
from core.documents import DocumentPage, DocumentSummary
from core.search.hybrid import FoundDocument
from plugins.relational_db.postgres import StoreDocumentTextChangedError
from ui.components.no_access import NO_ACCESS_MESSAGE

PAGE = str(Path(__file__).resolve().parents[3] / "src" / "ui" / "views" / "documents.py")
WHEN = datetime(2026, 1, 2, 3, 4, tzinfo=UTC)
# AppTest limit per run: the default 3 s is too short on a loaded machine (parallel gate).
_RUN_TIMEOUT = 30
UNREADABLE = "Documents cannot be read now."
BAD_QUERY = "Search text is not valid."
THROTTLED = "Too many searches in a short time. Try again later."
SEARCH_UNAVAILABLE = "Search unavailable. Try again later."
SECRET = "secret-sql http://internal"  # noqa: S105


def _doc(n: int, shared: bool = False) -> DocumentSummary:
    return DocumentSummary(f"id{n}", f"Title {n}", "src-a", "approved", WHEN, shared)


class FakeStore:
    """Records every call; ``total`` and ``rows`` shape the answer."""

    def __init__(self) -> None:
        self.total = 2
        self.rows: tuple[DocumentSummary, ...] = (_doc(1, True), _doc(2))
        self.sources = ["src-a", "src-b"]
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.list_error: Exception | None = None
        self.sources_error: Exception | None = None
        self.related_error: Exception | None = None
        self.related_laws: RelatedLaws | None = None

    def law_link_reader(self) -> FakeStore:
        return self

    def related(self, document_id: str) -> RelatedLaws | None:
        if self.related_error is not None:
            raise self.related_error
        return self.related_laws

    def list_document_sources(self, **kwargs: Any) -> list[str]:
        self.calls.append(("sources", kwargs))
        if self.sources_error is not None:
            raise self.sources_error
        return list(self.sources)

    def list_documents(self, **kwargs: Any) -> DocumentPage:
        self.calls.append(("list", kwargs))
        if self.list_error is not None:
            raise self.list_error
        return DocumentPage(self.rows, self.total)

    def list_calls(self) -> list[dict[str, Any]]:
        return [kw for name, kw in self.calls if name == "list"]


REDIS = object()
THROTTLE_VARS = ("DOCUMENTS_SEARCH_THROTTLE_MAX_HITS", "DOCUMENTS_SEARCH_THROTTLE_WINDOW_S")


class FakeThrottle:
    """Stand-in for ``ActorThrottle``: ``hit()`` returns/raises what *env* holds."""

    def __init__(self, env: Env, *args: Any, **kwargs: Any) -> None:
        self._env = env
        env.throttle_builds.append((args, kwargs))

    def hit(self, actor_id: str) -> bool:
        self._env.throttle_hits.append(actor_id)
        if self._env.throttle_error is not None:
            raise self._env.throttle_error
        return self._env.throttle_allowed


@dataclass
class Env:
    store: FakeStore
    tenant: str | None = "tenant-a"
    links: list[Any] = field(default_factory=list)
    throttle_allowed: bool = True
    throttle_error: Exception | None = None
    throttle_hits: list[str] = field(default_factory=list)
    throttle_builds: list[tuple[tuple[Any, ...], dict[str, Any]]] = field(default_factory=list)


@pytest.fixture
def env() -> Iterator[Env]:
    state = Env(FakeStore())
    with (
        patch("ui.components.auth._store", lambda: state.store),
        patch("ui.components.auth._redis_client", lambda: REDIS),
        patch("core.security.tenant.get_current_tenant", lambda: state.tenant),
        patch("streamlit.page_link", lambda *a, **k: state.links.append((a, k))),
        patch(
            "core.security.actor_throttle.ActorThrottle",
            lambda *a, **k: FakeThrottle(state, *a, **k),
        ),
    ):
        yield state


def _page(*, signed_in: bool = True, page: int | None = None, role: str = "admin") -> AppTest:
    at = AppTest.from_file(PAGE, default_timeout=_RUN_TIMEOUT)
    if signed_in:
        at.session_state["user"] = {"id": "u1", "role": role, "email": "u@x.com"}
    at.session_state["documents_user"] = "u1"
    if page is not None:
        at.session_state["documents_page"] = page
    at.run()
    assert not at.exception
    return at


def _texts(at: AppTest) -> list[str]:
    return [t.value for t in at.text]


def _apply(at: AppTest) -> AppTest:
    at.button(key="FormSubmitter:documents_form-Apply filters").click()
    at.run()
    assert not at.exception
    return at


def _button(at: AppTest, key: str) -> Any:
    return at.button(key=key)


def test_list_shows_page_line_total_and_table(env: Env) -> None:
    at = _page()
    assert "Page 1 of 1. 2 documents." in _texts(at)
    assert [t.value for t in at.title] == ["Documents"]
    frame = at.dataframe[0].value
    assert list(frame.columns) == ["Title", "Source", "Status", "Updated", "Scope"]
    assert list(frame["Scope"]) == ["Shared", "Tenant"]
    assert frame["Updated"][0] == "2026-01-02 03:04 UTC"
    assert env.store.list_calls() == [
        {
            "query": "",
            "source": None,
            "status": None,
            "area": None,
            "updated_from": None,
            "updated_before": None,
            "offset": 0,
            "limit": 20,
        }
    ]


def test_list_shows_flash_once(env: Env) -> None:
    at = AppTest.from_file(PAGE, default_timeout=_RUN_TIMEOUT)
    at.session_state["documents_user"] = "u1"
    at.session_state["user"] = {"id": "u1", "role": "user", "email": "u@x.com"}
    at.session_state["documents_flash"] = "Document approved."
    at.run()
    assert [s.value for s in at.success] == ["Document approved."]
    at.run()
    assert len(at.success) == 0


def test_empty_result_shows_page_line_and_no_match(env: Env) -> None:
    env.store.rows, env.store.total = (), 0
    at = _page()
    assert "Page 1 of 1. 0 documents." in _texts(at)
    assert "No documents match." in _texts(at)


def test_page_past_the_end_clamps_and_reruns(env: Env) -> None:
    env.store.total = 25
    at = _page(page=3)
    assert "Page 2 of 2. 25 documents." in _texts(at)
    assert at.session_state["documents_page"] == 1
    assert env.store.list_calls()[-1]["offset"] == 20


def test_filter_apply_passes_stripped_values_and_resets_page(env: Env) -> None:
    env.store.total = 100
    at = _page(page=2)
    at.text_input[0].input("  pesel  ")
    at.selectbox[0].select("src-b")
    at.selectbox[1].select("Needs review")
    _apply(at)
    assert env.store.list_calls()[-1] == {
        "query": "pesel",
        "source": "src-b",
        "status": "needs_review",
        "area": None,
        "updated_from": None,
        "updated_before": None,
        "offset": 0,
        "limit": 20,
    }
    assert at.session_state["documents_page"] == 0
    assert at.session_state["documents_selected"] is None
    assert at.session_state["documents_pending"] is None


def test_filter_fields_keep_their_identity_after_apply(env: Env) -> None:
    """A new widget id makes the browser drop the next value that the user enters."""
    at = _page()

    def ids() -> list[str]:
        return [at.text_input[0].id, at.selectbox[0].id, at.selectbox[1].id]

    before = ids()
    at.text_input[0].input("pesel")
    at.selectbox[0].set_value("src-a")
    at.selectbox[1].select("Approved")
    _apply(at)
    assert ids() == before


def test_filter_all_and_blank_search_pass_none_and_empty(env: Env) -> None:
    at = _page()
    at.text_input[0].input("   ")
    at.selectbox[0].select(None)
    at.selectbox[1].select("All")
    _apply(at)
    last = env.store.list_calls()[-1]
    assert (last["query"], last["source"], last["status"]) == ("", None, None)


def test_area_filter_is_passed_kept_and_cleared_by_all(env: Env) -> None:
    env.store.total = 100
    at = _page(page=2)
    assert at.selectbox[2].label == "Area of law"
    at.selectbox[2].select("Taxes")
    _apply(at)
    assert env.store.list_calls()[-1]["area"] == "taxes"
    assert env.store.list_calls()[-1]["offset"] == 0
    _apply(at)
    assert env.store.list_calls()[-1]["area"] == "taxes"
    at.selectbox[2].select("All")
    _apply(at)
    assert env.store.list_calls()[-1]["area"] is None


def test_date_filter_is_passed_kept_and_cleared(env: Env) -> None:
    env.store.total = 100
    at = _page(page=2)
    at.date_input[0].set_value(date(2026, 1, 2))
    at.date_input[1].set_value(date(2026, 1, 3))
    at.selectbox[2].select("Taxes")
    _apply(at)
    last = env.store.list_calls()[-1]
    assert last["updated_from"] == datetime(2026, 1, 2, tzinfo=UTC)
    assert last["updated_before"] == datetime(2026, 1, 4, tzinfo=UTC)
    assert (last["area"], last["offset"]) == ("taxes", 0)
    at.run()
    assert env.store.list_calls()[-1]["updated_from"] == datetime(2026, 1, 2, tzinfo=UTC)
    at.date_input[0].set_value(None)
    at.date_input[1].set_value(None)
    _apply(at)
    last = env.store.list_calls()[-1]
    assert (last["updated_from"], last["updated_before"]) == (None, None)


def test_date_filter_in_the_wrong_order_applies_nothing(env: Env) -> None:
    env.store.total = 100
    at = _page(page=2)
    at.text_input[0].input("pesel")
    at.date_input[0].set_value(date(2026, 1, 3))
    at.date_input[1].set_value(date(2026, 1, 2))
    _apply(at)
    # At the dates, and below the form for a closed popover.
    assert [e.value for e in at.error] == ["The first date must not be after the last date."] * 2
    last = env.store.list_calls()[-1]
    assert (last["query"], last["updated_from"], last["offset"]) == ("", None, 40)


def test_another_user_does_not_get_the_dates(env: Env) -> None:
    at = _page()
    at.date_input[0].set_value(date(2026, 1, 2))
    _apply(at)
    at.session_state["user"] = {"id": "u2", "role": "user", "email": "v@x.com"}
    at.run()
    assert env.store.list_calls()[-1]["updated_from"] is None
    assert at.date_input[0].value is None


def _following(at: AppTest, value: str) -> object:
    """The label or text of the element before the one that shows *value*."""
    order = [getattr(node, "label", getattr(node, "value", None)) for node in at.main]
    return order[order.index(value) - 1]


def test_filters_are_behind_one_button_and_named_when_active(env: Env) -> None:
    at = _page()
    popover = next(node for node in at.main if node.type == "popover")
    assert [box.label for box in popover.selectbox] == ["Source", "Status", "Area of law"]
    assert not any(t.startswith("Active filters:") for t in _texts(at))
    assert "Clear filters" not in [b.label for b in at.button]
    at.selectbox[0].select("src-a")
    at.selectbox[1].select("Approved")
    at.selectbox[2].select("Taxes")
    at.date_input[0].set_value(date(2026, 1, 2))
    _apply(at)
    assert (
        "Active filters: Source: src-a · Status: Approved · Area of law: Taxes"
        " · Updated here from 2026-01-02"
    ) in _texts(at)


def test_clear_filters_drops_every_filter_and_keeps_the_search_text(env: Env) -> None:
    env.store.total = 100
    at = _page()
    at.text_input[0].input("pesel")
    at.selectbox[0].select("src-a")
    at.selectbox[2].select("Taxes")
    at.date_input[1].set_value(date(2026, 1, 3))
    _apply(at)
    at.button(key="documents_clear").click()
    at.run()
    assert not at.exception
    last = env.store.list_calls()[-1]
    assert (last["query"], last["source"], last["area"]) == ("pesel", None, None)
    assert (last["updated_before"], last["offset"]) == (None, 0)
    assert [box.value for box in at.selectbox[:3]] == [None, "All", None]
    assert at.date_input[1].value is None
    assert "Clear filters" not in [b.label for b in at.button]


def test_wrong_date_order_is_said_at_the_dates(env: Env) -> None:
    at = _page()
    at.date_input[0].set_value(date(2026, 1, 3))
    at.date_input[1].set_value(date(2026, 1, 2))
    _apply(at)
    assert _following(at, "The first date must not be after the last date.") == "Updated here to"


def test_filter_unknown_stored_source_shows_all_and_passes_none(env: Env) -> None:
    at = AppTest.from_file(PAGE, default_timeout=_RUN_TIMEOUT)
    at.session_state["user"] = {"id": "u1", "role": "user", "email": "u@x.com"}
    at.session_state["documents_user"] = "u1"
    at.session_state["documents_source"] = "gone"
    at.run()
    assert not at.exception
    assert at.selectbox[0].options[0] == "All"
    assert at.selectbox[0].value is None
    assert env.store.list_calls()[-1]["source"] is None


def test_filter_source_that_goes_and_returns_stays_off(env: Env) -> None:
    """The box shows All after the source is gone, so the list must not filter by it later."""
    at = _page()
    at.selectbox[0].set_value("src-a")
    _apply(at)
    assert env.store.list_calls()[-1]["source"] == "src-a"
    before = env.store.sources
    for sources in ([s for s in before if s != "src-a"], before):
        env.store.sources = sources
        at.run()
        assert not at.exception
        assert env.store.list_calls()[-1]["source"] == at.selectbox[0].value


def test_filter_source_named_all_is_passed_and_unfiltered_is_none(env: Env) -> None:
    env.store.sources = ["All", "Source: All", "src-a"]
    at = _page()
    assert at.selectbox[0].label == "Source"
    assert at.selectbox[0].options == [
        "All",
        "Source: All",
        "Source: Source: All",
        "Source: src-a",
    ]
    at.selectbox[0].select("All")
    _apply(at)
    assert env.store.list_calls()[-1]["source"] == "All"
    assert at.session_state["documents_source"] == "All"
    at = _page()
    at.selectbox[0].select("Source: All")
    _apply(at)
    assert env.store.list_calls()[-1]["source"] == "Source: All"
    assert at.session_state["documents_source"] == "Source: All"
    fresh = _page()
    _apply(fresh)
    assert env.store.list_calls()[-1]["source"] is None
    assert fresh.session_state["documents_source"] is None


def test_page_next_and_previous_move_the_offset_by_20(env: Env) -> None:
    env.store.total = 100
    at = _page()
    assert _button(at, "documents_prev").disabled
    _button(at, "documents_next").click()
    at.run()
    assert env.store.list_calls()[-1]["offset"] == 20
    assert "Page 2 of 5. 100 documents." in _texts(at)
    _button(at, "documents_prev").click()
    at.run()
    assert env.store.list_calls()[-1]["offset"] == 0


def test_page_next_disabled_on_last_page(env: Env) -> None:
    env.store.total = 25
    at = _page(page=1)
    assert _button(at, "documents_next").disabled
    assert not _button(at, "documents_prev").disabled


def test_page_move_clears_selection_and_pending(env: Env) -> None:
    env.store.total = 100
    at = AppTest.from_file(PAGE, default_timeout=_RUN_TIMEOUT)
    at.session_state["user"] = {"id": "u1", "role": "user", "email": "u@x.com"}
    at.session_state["documents_user"] = "u1"
    at.session_state["documents_selected"] = "id1"
    at.session_state["documents_pending"] = {"action": "reject", "id": "id1"}
    at.run()
    _button(at, "documents_next").click()
    at.run()
    assert at.session_state["documents_selected"] is None
    assert at.session_state["documents_pending"] is None


def test_narrow_hint_only_above_10020(env: Env) -> None:
    env.store.total = 10021
    assert "Narrow the search to see more documents." in _texts(_page())
    env.store.total = 10020
    assert "Narrow the search to see more documents." not in _texts(_page())


def test_narrow_next_disabled_at_the_cap(env: Env) -> None:
    env.store.total = 10021
    at = _page(page=500)
    assert _button(at, "documents_next").disabled
    assert "Page 501 of 501. 10021 documents." in _texts(at)


def test_error_on_list_shows_fixed_text_without_raw_message(
    env: Env, caplog: pytest.LogCaptureFixture
) -> None:
    env.store.list_error = RuntimeError(SECRET)
    with caplog.at_level(logging.DEBUG):
        at = _page()
    assert [e.value for e in at.error] == [UNREADABLE]
    assert "secret-sql" not in str(at.error[0].value)
    assert "documents list failed: RuntimeError" in caplog.text
    assert "secret-sql" not in caplog.text
    assert len(at.dataframe) == 0


def test_error_on_sources_shows_fixed_text(env: Env) -> None:
    env.store.sources_error = RuntimeError(SECRET)
    at = _page()
    assert [e.value for e in at.error] == [UNREADABLE]
    assert env.store.list_calls() == []


def test_error_on_get_store_shows_fixed_text(env: Env) -> None:
    def boom() -> FakeStore:
        raise RuntimeError(SECRET)

    with patch("ui.components.auth._store", boom):
        at = _page()
    assert [e.value for e in at.error] == [UNREADABLE]


def test_error_value_error_shows_search_text_not_valid(env: Env) -> None:
    env.store.list_error = ValueError(SECRET)
    at = _page()
    assert [e.value for e in at.error] == [BAD_QUERY]


def test_error_timed_out_logs_distinct_line_and_shows_unreadable(
    env: Env, caplog: pytest.LogCaptureFixture
) -> None:
    from plugins.relational_db.postgres import StoreQueryTimedOutError

    env.store.list_error = StoreQueryTimedOutError("documents list query canceled")
    with caplog.at_level(logging.DEBUG):
        at = _page()
    assert [e.value for e in at.error] == [UNREADABLE]
    assert "documents list timed out: StoreQueryTimedOutError" in caplog.text
    assert "documents list failed:" not in caplog.text


# --- T1 (#333): throttle at _page() entry, before _load_sources/_fetch ---------------


def test_normal_search_passes_throttle_and_reaches_both_store_calls(env: Env) -> None:
    at = _page()
    assert not at.exception
    assert env.throttle_hits == ["u1"]
    assert [n for n, _ in env.store.calls] == ["sources", "list"]


def test_over_limit_actor_rejected_before_either_store_call(
    env: Env, caplog: pytest.LogCaptureFixture
) -> None:
    env.throttle_allowed = False
    with caplog.at_level(logging.WARNING):
        at = _page()
    assert [e.value for e in at.error] == [THROTTLED]
    assert env.store.calls == []
    assert "documents list throttled" in caplog.text


def test_over_limit_blocks_paging_rerun(env: Env) -> None:
    env.store.total = 100
    at = _page()
    calls_before = len(env.store.list_calls())
    env.throttle_allowed = False
    _button(at, "documents_next").click()
    at.run()
    assert [e.value for e in at.error] == [THROTTLED]
    assert len(env.store.list_calls()) == calls_before


def test_over_limit_blocks_search_submit_rerun(env: Env) -> None:
    at = _page()
    calls_before = len(env.store.list_calls())
    env.throttle_allowed = False
    at.text_input[0].input("pesel")
    _apply(at)
    assert [e.value for e in at.error] == [THROTTLED]
    assert len(env.store.list_calls()) == calls_before


def test_over_limit_blocks_approve_reject_confirm_cancel_reruns(renv: Env) -> None:
    for key, pending in (
        ("documents_approve", None),
        ("documents_reject", None),
        ("documents_confirm", {"action": "reject", "id": "id1"}),
        ("documents_cancel", {"action": "reject", "id": "id1"}),
    ):
        renv.throttle_allowed = True
        at = _open("admin", pending)
        renv.throttle_allowed = False
        _button(at, key).click()
        at.run()
        assert [e.value for e in at.error] == [THROTTLED]
        assert _store_calls(renv) == []


def test_within_limit_paging_and_review_actions_all_succeed(renv: Env) -> None:
    at = _open("admin")
    assert not at.exception
    _button(at, "documents_approve").click()
    at.run()
    assert not at.exception
    assert "Approve this document?" in _texts(at)
    _button(at, "documents_confirm").click()
    at.run()
    assert not at.exception
    assert [s.value for s in at.success] == ["Document approved."]
    assert "approve" in _store_calls(renv)


def test_redis_error_from_throttle_fails_closed(env: Env, caplog: pytest.LogCaptureFixture) -> None:
    env.throttle_error = RedisConnectionError("valkey down at 10.0.0.1")
    with caplog.at_level(logging.ERROR):
        at = _page()
    assert [e.value for e in at.error] == [SEARCH_UNAVAILABLE]
    assert env.store.calls == []
    assert "valkey" not in _all_text(at)
    assert "documents search throttle unavailable: ConnectionError" in caplog.text


def test_throttle_is_built_from_the_default_settings(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in THROTTLE_VARS:
        monkeypatch.delenv(name, raising=False)
    _page()
    assert env.throttle_builds == [((REDIS, 30, 10, "documents:search:"), {})]


def test_throttle_is_built_from_the_configured_settings(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DOCUMENTS_SEARCH_THROTTLE_MAX_HITS", "7")
    monkeypatch.setenv("DOCUMENTS_SEARCH_THROTTLE_WINDOW_S", "120")
    _page()
    assert env.throttle_builds == [((REDIS, 7, 120, "documents:search:"), {})]


@pytest.mark.parametrize("name", THROTTLE_VARS)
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
    assert [e.value for e in at.error] == [SEARCH_UNAVAILABLE]
    assert env.store.calls == []
    assert name not in _all_text(at)
    assert "documents search throttle unavailable: ValueError" in caplog.text


def _all_text(at: AppTest) -> str:
    return " ".join(_texts(at)) + " ".join(e.value for e in at.error)


def test_tenant_missing_shows_no_access_and_no_store_call(env: Env) -> None:
    env.tenant = None
    at = _page()
    assert [w.value for w in at.warning] == [NO_ACCESS_MESSAGE]
    assert env.store.calls == []
    assert len(at.title) == 0


def test_tenant_unsigned_visitor_is_stopped(env: Env) -> None:
    at = _page(signed_in=False)
    assert len(at.title) == 0
    assert env.store.calls == []


def test_tenant_id_is_never_passed_to_the_store(env: Env) -> None:
    env.store.total = 100
    at = _page()
    _button(at, "documents_next").click()
    at.run()
    _apply(at)
    assert env.store.calls
    assert all("tenant_id" not in kwargs for _, kwargs in env.store.calls)


# --- T8: detail and admin review ------------------------------------------------------

NOT_FOUND = "Document not found."
FAILED = "The review action failed. Try again later."
EXPIRED = "Session expired. Sign in again."


class ReviewStore(FakeStore):
    """Adds get_document, approve and reject; ``order`` records the call sequence."""

    def __init__(self) -> None:
        super().__init__()
        self.doc: dict[str, Any] | None = {
            "id": "id1",
            "title": "Title 1",
            "content": "body",
            "source": "src-a",
            "source_url": "https://example.org/a",
            "last_updated": WHEN.isoformat(),
            "metadata": {"k": "v"},
            "status": "needs_review",
        }
        self.order: list[str] = []
        self.write_error: Exception | None = None
        self.recheck_none = False
        self.before_write: Callable[[], None] | None = None
        self.approved_hash: str | None = None
        self.reads = 0

    def get_document(self, document_id: str, **kwargs: Any) -> dict[str, Any] | None:
        self.calls.append(("get", {"id": document_id, **kwargs}))
        self.order.append("get")
        self.reads += 1
        if self.recheck_none and self.reads > 2:
            return None
        return self.doc

    def approve(self, document_id: str, area: str | None = None, *, expected_hash: str) -> None:
        self.order.append("approve")
        self.area = area
        if self.before_write is not None:
            self.before_write()
        if expected_hash != text_digest((self.doc or {})["content"]):
            raise StoreDocumentTextChangedError(document_id)
        self.approved_hash = expected_hash
        if self.write_error is not None:
            raise self.write_error

    def reject(self, document_id: str) -> None:
        self.order.append("reject")
        if self.write_error is not None:
            raise self.write_error
        self.rows = tuple(r for r in self.rows if r.id != document_id)
        self.total = len(self.rows)


@pytest.fixture
def renv() -> Iterator[Env]:
    state = Env(ReviewStore())
    with (
        patch("ui.components.auth._store", lambda: state.store),
        patch("ui.components.auth._redis_client", lambda: REDIS),
        patch("core.security.tenant.get_current_tenant", lambda: state.tenant),
        patch("streamlit.page_link", lambda *a, **k: state.links.append((a, k))),
        patch(
            "core.security.actor_throttle.ActorThrottle",
            lambda *a, **k: FakeThrottle(state, *a, **k),
        ),
    ):
        yield state


def _rs(env: Env) -> ReviewStore:
    assert isinstance(env.store, ReviewStore)
    return env.store


def _rs_doc() -> dict[str, Any] | None:
    import ui.components.auth as auth

    store: Any = auth._store()  # the fake of the ``renv`` fixture
    return store.doc


def _open(role: str = "admin", pending: dict[str, str] | None = None) -> AppTest:
    at = AppTest.from_file(PAGE, default_timeout=_RUN_TIMEOUT)
    at.session_state["user"] = {"id": "u1", "role": role, "email": "u@x.com"}
    at.session_state["documents_user"] = "u1"
    at.session_state["documents_selected"] = "id1"
    doc = _rs_doc()
    if role == "user" and doc is not None:
        doc["status"] = "approved"  # a reader opens approved documents only
    if pending is not None:
        at.session_state["documents_pending"] = pending
    at.run()
    assert not at.exception
    return at


def _click(at: AppTest, key: str) -> AppTest:
    at.button(key=key).click()
    at.run()
    assert not at.exception
    return at


def _store_calls(env: Env) -> list[str]:
    return [n for n in _rs(env).order if n != "get"]


def test_detail_shows_fields_as_plain_text(renv: Env) -> None:
    _rs(renv).doc = {
        **(_rs(renv).doc or {}),
        "title": "**<b>T</b>**",
        "content": "<script>x</script> [l](javascript:1)",
        "metadata": {"m": "<i>z</i>", "n": 1},
    }
    at = _open("user")
    texts = _texts(at)
    assert "**<b>T</b>**" in texts
    assert "<script>x</script> [l](javascript:1)" in texts
    assert "Source: src-a" in texts
    assert "Status: approved" in texts
    assert "Updated 2026-01-02 03:04 UTC" in texts
    assert at.code[0].language == "json"
    assert '"m": "<i>z</i>"' in at.code[0].value
    assert any("[Source](https://example.org/a)" in m.value for m in at.markdown)
    assert all("tenant_id" not in kw for _, kw in renv.store.calls)


@pytest.mark.parametrize("empty", [None, {}])
def test_detail_without_metadata_shows_no_json_block(
    renv: Env, empty: dict[str, Any] | None
) -> None:
    _rs(renv).doc = {**(_rs(renv).doc or {}), "metadata": empty}
    at = _open("user")
    assert len(at.code) == 0
    assert "body" in _texts(at)


@pytest.mark.parametrize(
    ("metadata", "line"),
    [
        ({"origin": "scan"}, "Text origin: Scan (read by OCR)"),
        ({"origin": "<b>x</b>"}, None),
        (None, None),
    ],
)
def test_detail_shows_the_text_origin(renv: Env, metadata: Any, line: str | None) -> None:
    _rs(renv).doc = {**(_rs(renv).doc or {}), "metadata": metadata}
    found = [t for t in _texts(_open("user")) if t.startswith("Text origin")]
    assert found == ([line] if line else [])


def test_detail_missing_document_shows_not_found(renv: Env) -> None:
    _rs(renv).doc = None
    at = _open("user")
    assert [e.value for e in at.error] == [NOT_FOUND]


def test_detail_read_error_shows_fixed_text(renv: Env) -> None:
    def boom(*a: Any, **k: Any) -> None:
        raise RuntimeError(SECRET)

    _rs(renv).get_document = boom  # type: ignore[method-assign]
    at = _open("user")
    assert [e.value for e in at.error] == ["Documents cannot be read now."]


def test_detail_pick_not_on_page_is_dropped(renv: Env) -> None:
    at = AppTest.from_file(PAGE, default_timeout=_RUN_TIMEOUT)
    at.session_state["user"] = {"id": "u1", "role": "user", "email": "u@x.com"}
    at.session_state["documents_user"] = "u1"
    at.session_state["documents_selected"] = "gone"
    at.run()
    assert not at.exception
    assert at.session_state["documents_selected"] is None
    assert not [c for c in renv.store.calls if c[0] == "get"]


def test_detail_pick_selectbox_opens_document(renv: Env) -> None:
    at = _page()
    pick = at.selectbox(key="documents_pick")
    assert pick.value is None
    pick.select("id1")
    at.run()
    assert at.session_state["documents_selected"] == "id1"
    assert "Status: needs_review" in _texts(at)


def test_http_source_shows_as_text_not_link(renv: Env) -> None:
    _rs(renv).doc = {**(_rs(renv).doc or {}), "source_url": "http://example.org/a"}
    at = _open("user")
    assert "Source: http://example.org/a" in _texts(at)
    assert not any("](http" in m.value for m in at.markdown)
    _rs(renv).doc = {**(_rs(renv).doc or {}), "source_url": "javascript:alert(1)"}
    at = _open("user")
    assert "Source: javascript:alert(1)" in _texts(at)


def test_shortened_text_cut_with_note(renv: Env) -> None:
    _rs(renv).doc = {**(_rs(renv).doc or {}), "content": "a" * 100001}
    at = _open("user")
    assert "a" * 100000 in _texts(at)
    assert "a" * 100001 not in _texts(at)
    assert "Text shortened. Open the source for the full text." in _texts(at)


def test_shortened_exact_limit_has_no_note(renv: Env) -> None:
    _rs(renv).doc = {**(_rs(renv).doc or {}), "content": "a" * 100000}
    at = _open("user")
    assert "a" * 100000 in _texts(at)
    assert "Text shortened. Open the source for the full text." not in _texts(at)


def test_approve_user_sees_no_review_buttons(renv: Env) -> None:
    at = _open("user")
    keys = [b.key for b in at.button]
    assert "documents_approve" not in keys
    assert "documents_reject" not in keys


def test_approve_hidden_for_approved_row_reject_stays(renv: Env) -> None:
    _rs(renv).doc = {**(_rs(renv).doc or {}), "status": "approved"}
    at = _open("admin")
    keys = [b.key for b in at.button]
    assert "documents_approve" not in keys
    assert at.button(key="documents_reject").label == "Delete document"


def test_approved_document_is_deleted_not_rejected(renv: Env) -> None:
    _rs(renv).doc = {**(_rs(renv).doc or {}), "status": "approved"}
    at = _open("admin")
    _click(at, "documents_reject")
    assert "Delete this document? Its address is not fetched again." in _texts(at)
    _click(at, "documents_confirm")
    assert _store_calls(renv) == ["reject"]
    assert [s.value for s in at.success] == ["Document deleted."]


def test_unapproved_document_keeps_the_reject_label(renv: Env) -> None:
    assert _open("admin").button(key="documents_reject").label == "Reject"


def test_approve_click_asks_then_confirm_recheck_before_write(renv: Env) -> None:
    at = _open("admin")
    _click(at, "documents_approve")
    assert "Approve this document?" in _texts(at)
    assert _store_calls(renv) == []
    renv.store.calls.clear()
    _rs(renv).order.clear()
    _click(at, "documents_confirm")
    order = _rs(renv).order
    assert order.index("approve") > 0
    assert order[order.index("approve") - 1] == "get"
    assert [s.value for s in at.success] == ["Document approved."]
    assert at.session_state["documents_pending"] is None
    at.run()
    assert len(at.success) == 0


def test_starting_an_approval_keeps_the_area_filter(renv: Env) -> None:
    at = _open("admin")
    at.selectbox[2].select("Taxes")
    _apply(at)
    at.selectbox(key="documents_pick").set_value("id1")
    at.run()
    _click(at, "documents_approve")
    assert at.session_state["documents_area_filter"] == "taxes"
    assert renv.store.list_calls()[-1]["area"] == "taxes"


@pytest.mark.parametrize("area", [None, "taxes"])
def test_approve_passes_the_chosen_area(renv: Env, area: str | None) -> None:
    at = _open("admin")
    _click(at, "documents_approve")
    box = at.selectbox(key="documents_area")
    assert box.options == ["Not set", "Family", "Child care", "Taxes", "Anti-discrimination"]
    assert box.value is None
    if area is not None:
        box.set_value(area)
    _click(at, "documents_confirm")
    assert _store_calls(renv) == ["approve"]
    assert _rs(renv).area == area


def test_area_choice_is_not_kept_for_the_next_approve(renv: Env) -> None:
    at = _open("admin")
    _click(at, "documents_approve")
    at.selectbox(key="documents_area").set_value("taxes")
    _click(at, "documents_cancel")
    _click(at, "documents_approve")
    assert at.selectbox(key="documents_area").value is None


def test_reject_does_not_ask_for_an_area(renv: Env) -> None:
    at = _open("admin")
    _click(at, "documents_reject")
    assert "documents_area" not in [box.key for box in at.selectbox]


def test_detail_shows_document_type_and_area_when_set(renv: Env) -> None:
    assert not [t for t in _texts(_open("user")) if t.startswith(("Document type", "Area"))]
    _rs(renv).doc = {**(_rs(renv).doc or {}), "doc_type": "Ustawa", "area": "child_care"}
    texts = _texts(_open("user"))
    assert "Document type: Ustawa" in texts
    assert "Area of law: Child care" in texts


def test_reject_confirm_removes_row_and_flashes_once(renv: Env) -> None:
    at = _open("admin")
    _click(at, "documents_reject")
    assert "Reject this document? The document is deleted." in _texts(at)
    _click(at, "documents_confirm")
    assert _store_calls(renv) == ["reject"]
    assert [s.value for s in at.success] == ["Document rejected."]
    assert at.session_state["documents_selected"] is None
    assert "Title 1" not in [r["Title"] for r in at.dataframe[0].value.to_dict("records")]
    at.run()
    assert len(at.success) == 0


def test_cancel_clears_pending_and_calls_nothing(renv: Env) -> None:
    at = _open("admin", {"action": "reject", "id": "id1"})
    _click(at, "documents_cancel")
    assert at.session_state["documents_pending"] is None
    assert _store_calls(renv) == []


def test_confirm_pending_for_other_id_is_not_shown(renv: Env) -> None:
    at = _open("admin", {"action": "reject", "id": "other"})
    assert "documents_confirm" not in [b.key for b in at.button]
    assert _store_calls(renv) == []


def test_confirm_recheck_none_shows_not_found_and_writes_nothing(renv: Env) -> None:
    _rs(renv).recheck_none = True
    at = _open("admin", {"action": "reject", "id": "id1"})
    assert [e.value for e in at.error] == []
    _click(at, "documents_confirm")
    assert [e.value for e in at.error] == [NOT_FOUND]
    assert _store_calls(renv) == []
    assert at.session_state["documents_pending"] is None
    assert at.session_state["documents_selected"] is None


@pytest.mark.parametrize("action", ["approve", "reject"])
@pytest.mark.parametrize(
    ("error", "text"),
    [
        ("principal", EXPIRED),
        ("missing", NOT_FOUND),
        ("other", FAILED),
    ],
)
def test_confirm_error_map_shows_fixed_text(
    renv: Env, action: str, error: str, text: str, caplog: pytest.LogCaptureFixture
) -> None:
    from core.security import PrincipalRequiredError
    from plugins.relational_db.postgres import StoreDocumentNotFoundError

    errors: dict[str, Exception] = {
        "principal": PrincipalRequiredError(SECRET),
        "missing": StoreDocumentNotFoundError(SECRET),
        "other": RuntimeError(SECRET),
    }
    _rs(renv).write_error = errors[error]
    at = _open("admin")
    _click(at, f"documents_{action}")
    with caplog.at_level(logging.DEBUG):
        _click(at, "documents_confirm")
    assert [e.value for e in at.error] == [text]
    assert "secret-sql" not in caplog.text
    assert "secret-sql" not in str([e.value for e in at.error])
    assert len(at.success) == 0


# --- the text changes while the admin reads ----------------------------------------------

TEXT_CHANGED = "The text of this document changed. Read the new text before you approve it."
APPROVE_SHORTENED = (
    "The page shows only the first 100,000 characters. Your approval covers the full text. "
    "Read the rest at the source first."
)
MOVED = "This document is no longer on this page of the list. Nothing was approved."


def _fetch_new_text(env: Env, body: str = "new body") -> None:
    _rs(env).doc = {**(_rs(env).doc or {}), "content": body}


def _warnings(at: AppTest) -> list[str]:
    return [w.value for w in at.warning]


def _assert_stopped(at: AppTest) -> None:
    assert _warnings(at) == [TEXT_CHANGED]
    assert "new body" in _texts(at)
    assert "body" not in _texts(at)
    assert "documents_confirm" not in [b.key for b in at.button]
    assert len(at.success) == 0


def _approve_and_check(at: AppTest, env: Env) -> None:
    """The message stays at the question, and the approval names the new text."""
    _click(at, "documents_approve")
    assert _warnings(at) == [TEXT_CHANGED]
    _click(at, "documents_confirm")
    assert _rs(env).approved_hash == text_digest("new body")
    assert [s.value for s in at.success] == ["Document approved."]
    assert _warnings(at) == []


def test_text_changed_before_approve_ignores_the_click(renv: Env) -> None:
    at = _open("admin")
    assert _warnings(at) == []
    _fetch_new_text(renv)
    _click(at, "documents_approve")
    _assert_stopped(at)
    assert _store_calls(renv) == []
    _approve_and_check(at, renv)


@pytest.mark.parametrize("body", ["new body", "new body "])
def test_text_changed_before_confirm_drops_the_approval(renv: Env, body: str) -> None:
    _fetch_new_text(renv, "new body\n")
    at = _open("admin")
    _click(at, "documents_approve")
    _fetch_new_text(renv, body)
    _click(at, "documents_confirm")
    assert _warnings(at) == [TEXT_CHANGED]
    assert body.strip() in [t.strip() for t in _texts(at)]
    assert _store_calls(renv) == []
    assert at.session_state["documents_pending"] is None


def test_text_changed_after_the_cut_drops_the_approval(renv: Env) -> None:
    """The marker covers the full text, also the part that the page does not show."""
    _fetch_new_text(renv, "a" * 100000 + "old end")
    at = _open("admin")
    _click(at, "documents_approve")
    assert _warnings(at) == [APPROVE_SHORTENED]
    _fetch_new_text(renv, "a" * 100000 + "new end")
    _click(at, "documents_confirm")
    assert _warnings(at) == [TEXT_CHANGED]
    assert _store_calls(renv) == []


def test_reject_of_a_shortened_text_has_no_approval_note(renv: Env) -> None:
    _fetch_new_text(renv, "a" * 100001)
    at = _open("admin")
    _click(at, "documents_reject")
    assert _warnings(at) == []


def test_text_changed_during_the_write_shows_the_new_text(
    renv: Env, caplog: pytest.LogCaptureFixture
) -> None:
    at = _open("admin")
    _click(at, "documents_approve")
    _rs(renv).before_write = lambda: _fetch_new_text(renv)
    _click(at, "documents_confirm")
    _rs(renv).before_write = None
    _assert_stopped(at)
    assert _rs(renv).approved_hash is None
    assert "StoreDocumentTextChangedError" in caplog.text
    _approve_and_check(at, renv)


def test_recheck_read_does_not_replace_the_marker(renv: Env) -> None:
    """The read inside Confirm sees a text that the page never showed."""
    at = _open("admin")
    _click(at, "documents_approve")
    store = _rs(renv)
    read = store.get_document
    reads: list[str] = []

    def get_document(document_id: str, **kwargs: Any) -> dict[str, Any] | None:
        reads.append(document_id)
        if len(reads) == 2:
            _fetch_new_text(renv)
        return read(document_id, **kwargs)

    store.get_document = get_document  # type: ignore[method-assign]
    _click(at, "documents_confirm")
    _assert_stopped(at)
    assert store.approved_hash is None


def test_text_changed_during_a_visit_to_another_document(renv: Env) -> None:
    at = _open("admin")
    _click(at, "documents_approve")
    first = _rs(renv).doc or {}
    _rs(renv).doc = {**first, "id": "id2", "content": "other"}
    at.selectbox(key="documents_pick").select("id2").run()
    assert _warnings(at) == []
    _rs(renv).doc = {**first, "content": "new body"}
    at.selectbox(key="documents_pick").select("id1").run()
    _assert_stopped(at)
    _rs(renv).doc = {**first, "id": "id2", "content": "other"}
    at.selectbox(key="documents_pick").select("id2").run()
    assert _warnings(at) == []


def test_document_that_left_the_page_during_an_approval(renv: Env) -> None:
    at = _open("admin")
    _click(at, "documents_approve")
    _rs(renv).rows = (_doc(2),)
    _click(at, "documents_confirm")
    assert _warnings(at) == [MOVED]
    assert _store_calls(renv) == []
    at.run()
    assert _warnings(at) == []


def test_document_that_left_the_page_during_the_write(renv: Env) -> None:
    at = _open("admin")
    _click(at, "documents_approve")

    def fetch() -> None:
        _fetch_new_text(renv)
        _rs(renv).rows = (_doc(2),)

    _rs(renv).before_write = fetch
    _click(at, "documents_confirm")
    assert _warnings(at) == [MOVED]
    assert _rs(renv).approved_hash is None


def test_document_that_left_the_page_without_an_approval_gives_no_message(renv: Env) -> None:
    at = _open("admin")
    _rs(renv).rows = (_doc(2),)
    at.run()
    assert _warnings(at) == []


def test_text_changed_keeps_an_open_reject(renv: Env) -> None:
    at = _open("admin")
    _click(at, "documents_reject")
    _fetch_new_text(renv)
    _click(at, "documents_confirm")
    assert _store_calls(renv) == ["reject"]


def test_text_changed_gives_a_user_no_message(renv: Env) -> None:
    at = _open("user")
    _fetch_new_text(renv)
    at.run()
    assert _warnings(at) == []


def test_other_user_does_not_see_previous_search_or_pending(renv: Env) -> None:
    at = AppTest.from_file(PAGE, default_timeout=_RUN_TIMEOUT)
    at.session_state["user"] = {"id": "u2", "role": "admin", "email": "b@x.com"}
    at.session_state["documents_user"] = "u1"
    at.session_state["documents_query"] = "private"
    at.session_state["documents_selected"] = "id1"
    at.session_state["documents_pending"] = {"action": "reject", "id": "id1"}
    at.run()
    assert not at.exception
    assert at.session_state["documents_query"] == ""
    assert at.session_state["documents_pending"] is None
    assert at.session_state["documents_user"] == "u2"
    assert "documents_confirm" not in [b.key for b in at.button]
    assert _rs(renv).list_calls()[-1]["query"] == ""


def test_absent_user_key_resets_state(renv: Env) -> None:
    at = AppTest.from_file(PAGE, default_timeout=_RUN_TIMEOUT)
    at.session_state["user"] = {"id": "u1", "role": "user", "email": "u@x.com"}
    at.session_state["documents_query"] = "stale"
    at.run()
    assert not at.exception
    assert at.session_state["documents_query"] == ""


def test_non_admin_crafted_pending_does_not_write(renv: Env) -> None:
    at = _open("user", {"action": "reject", "id": "id1"})
    assert "documents_confirm" not in [b.key for b in at.button]
    assert _store_calls(renv) == []


def test_confirm_itself_refuses_a_non_admin() -> None:
    source = Path(PAGE).read_text(encoding="utf-8").replace("\n_page()\n", "\n")
    namespace: dict[str, Any] = {"__name__": "documents_under_test"}
    exec(compile(source, PAGE, "exec"), namespace)  # noqa: S102
    store = ReviewStore()
    namespace["_confirm"](
        store, {"id": "u1", "role": "user"}, {"action": "reject", "id": "id1"}, None
    )
    assert store.order == []


# --- a document opened from a search result -----------------------------------------


class _OneDocument(FakeStore):
    def __init__(self, content: str | None) -> None:
        super().__init__()
        self.content = content

    def get_document(self, document_id: str, **kwargs: Any) -> dict[str, Any] | None:
        self.calls.append(("get", {"id": document_id}))
        if self.content is None:
            return None
        return {
            "id": document_id,
            "title": "Civil Code",
            "source": "sejm_eli",
            "status": "approved",
            "metadata": {},
            "content": self.content,
            "last_updated": WHEN.isoformat(),
            "source_url": "https://api.sejm.gov.pl/eli/acts/DU/1964/93/text.html",
        }


def _opened(
    env: Env, content: str | None, role: str = "admin", found: tuple[str, str] | None = None
) -> AppTest:
    env.store = _OneDocument(content)
    at = AppTest.from_file(PAGE, default_timeout=_RUN_TIMEOUT)
    at.session_state["user"] = {"id": "u1", "role": role, "email": "u@x.com"}
    at.query_params["document"] = "id7"
    if found is not None:
        at.session_state["documents_found"] = found
    at.run()
    assert not at.exception
    return at


def test_an_opened_document_shows_its_full_text_read_only(env: Env) -> None:
    text = "a" * 150_000 + " Art. 999"
    at = _opened(env, text)
    assert text in _texts(at)
    assert [b.label for b in at.button] == ["Show all documents"]
    assert [b.proto.label for b in at.get("link_button")] == ["Official source", "PDF"]
    assert env.store.list_calls() == []


_LAW = "Ustawa\nArt. 1. Pierwszy.\nArt. 2. Drugi przepis.\n§ 2. Dalej o terminie.\nArt. 3. Trzeci."


@pytest.mark.parametrize(
    ("content", "quote", "shown_from"),
    [
        (_LAW, "o terminie.", "Art. 2."),
        (_LAW, "Art. 3. Trzeci.", "Art. 3."),
        # The quote begins with the tail of Art. 1, as a chunk with overlap does.
        (_LAW, "Pierwszy.\nArt. 2. Drugi przepis.", "Art. 2."),
        (f"Wstęp\nArt. 1. {'x' * 300}\nArt. 2. Drugi.", f"{'x' * 200}\nArt. 2. Drugi.", "Art. 1."),
        ("Wstęp\nPierwszy akapit.\nDrugi o terminie.", "o terminie.", "Drugi"),
    ],
)
def test_an_opened_result_starts_at_its_article(
    env: Env, content: str, quote: str, shown_from: str
) -> None:
    at = _opened(env, content, found=("id7", quote))
    assert content[content.index(shown_from) :] in _texts(at)
    assert content not in _texts(at)
    at.toggle[0].set_value(True)
    at.run()
    assert not at.exception
    assert content in _texts(at)


@pytest.mark.parametrize(
    "found", [("id7", "not in the text"), ("other", "Trzeci."), ("id7", "Ustawa")]
)
def test_an_opened_result_without_a_place_starts_at_the_top(
    env: Env, found: tuple[str, str]
) -> None:
    at = _opened(env, _LAW, found=found)
    assert _LAW in _texts(at)
    assert "documents_from_start" not in [t.key for t in at.toggle]


def test_an_opened_document_that_cannot_be_read_is_not_found(env: Env) -> None:
    at = _opened(env, None, role="user")
    assert [e.value for e in at.error] == ["Document not found."]


def test_all_documents_goes_back_to_the_list(env: Env) -> None:
    at = _opened(env, "text", role="user")
    env.store.total, env.store.rows = 1, (_doc(1),)
    at.button[0].click()
    at.run()
    assert not at.exception
    assert "document" not in at.query_params
    assert env.store.list_calls()


_RELATED = RelatedLaws(
    (
        RelatedLaw("DU/1964/93", ("AMENDS", "CITES"), "id9", "Civil Code"),
        RelatedLaw("DU/1999/1", ("CITES",), None, None),
    ),
    (RelatedLaw("DU/1964/93", ("REPEALS",), "id9", "Civil Code"),),
)


def _opened_related(
    env: Env, related: RelatedLaws | None, error: Exception | None = None
) -> AppTest:
    store = _OneDocument("body")
    store.related_laws, store.related_error = related, error
    env.store = store
    at = AppTest.from_file(PAGE, default_timeout=_RUN_TIMEOUT)
    at.session_state["user"] = {"id": "u1", "role": "user", "email": "u@x.com"}
    at.query_params["document"] = "id7"
    at.run()
    assert not at.exception
    return at


def test_related_laws_are_listed_and_one_opens(env: Env) -> None:
    at = _opened_related(env, _RELATED)
    assert [h.value for h in at.subheader] == [
        "This law refers to",
        "Laws that refer to this law",
    ]
    for line in (
        "Kodeks cywilny (amends, cites)",
        "Journal of Laws 1999, item 1 (cites), not in Documents",
        "Kodeks cywilny (repeals)",
    ):
        assert line in _texts(at)
    # One law in both lists has a button in each; one outside Documents has none to open it.
    assert [b.label for b in at.button][1:] == ["Open DU/1964/93"] * 2
    _click(at, "documents_in_DU/1964/93")
    assert at.query_params["document"] == "id9"


def test_related_laws_are_hidden_for_a_document_that_is_not_a_law(env: Env) -> None:
    at = _opened_related(env, None)
    assert not at.subheader


def test_related_laws_that_cannot_be_read_keep_the_page(env: Env) -> None:
    at = _opened_related(env, None, RuntimeError(SECRET))
    assert "Related laws cannot be read now." in _texts(at)
    assert "body" in _texts(at)
    assert SECRET not in _all_text(at)


def test_related_laws_say_when_a_list_is_empty_or_cut(env: Env) -> None:
    many = tuple(RelatedLaw(f"DU/2000/{n}", ("CITES",), None, None) for n in range(101))
    at = _opened_related(env, RelatedLaws(many, ()))
    assert "Journal of Laws 2000, item 99 (cites), not in Documents" in _texts(at)
    assert "Journal of Laws 2000, item 100 (cites), not in Documents" not in _texts(at)
    assert "Only the first 100 laws are shown." in _texts(at)
    assert "No links found." in _texts(at)


_OUTSIDE = RelatedLaws(
    (
        RelatedLaw("DU/1964/93", ("CITES",), None, "Kodeks cywilny", True, True, dated=True),
        RelatedLaw("MP/2001/5", ("CITES",), None, None),
        RelatedLaw("DU/2000/7", ("CITES",), None, "Scanned act", text_pdf=True),
    ),
    (),
)


def test_a_law_outside_documents_shows_its_title_and_where_to_read_it(env: Env) -> None:
    at = _opened_related(env, _OUTSIDE)
    for line in (
        "Kodeks cywilny (cites), not in Documents",
        "Monitor Polski 2001, item 5 (cites), not in Documents",
        "Scanned act (cites), not in Documents",
    ):
        assert line in _texts(at)
    links = [(e.proto.label, e.proto.url) for e in at.get("link_button")]
    acts = "https://api.sejm.gov.pl/eli/acts/"
    assert ("Official source", acts + "DU/1964/93/text.html") in links
    assert ("PDF", acts + "DU/1964/93/text.pdf") in links
    assert ("PDF", acts + "DU/2000/7/text.pdf") in links
    # Only the files that the Sejm has.
    assert not [url for _, url in links if "DU/2000/7/text.html" in url or "MP/" in url]
    assert [b.label for b in at.button if b.label.startswith("Read in")] == [
        "Read in Law on a date: Kodeks cywilny"
    ]


def test_the_law_on_a_date_button_opens_the_read_tab_on_that_law(env: Env) -> None:
    at = _opened_related(env, _OUTSIDE)
    with patch("streamlit.switch_page") as switch:
        _click(at, "documents_dated_out_DU/1964/93")
    switch.assert_called_once_with("views/law.py")
    assert at.session_state["law_read_law"] == "DU/1964/93"
    assert at.session_state["law_tabs"] == "Read a law"


@pytest.mark.parametrize(
    ("queue", "note"),
    [
        (
            LinkQueue.WAITING,
            "Links are still being prepared. Open the page again in a few minutes.",
        ),
        (LinkQueue.FAILED, "Links could not be prepared yet."),
    ],
)
def test_an_empty_list_says_when_links_are_not_prepared(
    env: Env, queue: LinkQueue, note: str
) -> None:
    at = _opened_related(env, RelatedLaws((), (), queue, None))
    assert note in _texts(at)
    assert _texts(at).count("No links found.") == 1  # the list with nothing queued


def _similar_page(env: Env, result: Any, *, role: str = "user", picked: bool = False) -> AppTest:
    def find(document_id: str) -> Any:
        env.links.append(document_id)
        if isinstance(result, Exception):
            raise result
        return result

    patcher = patch("ui.search_service.find_similar_documents", find)
    patcher.start()
    env.store.get_document = lambda doc_id: {  # type: ignore[attr-defined]
        "id": doc_id,
        "title": "Title 1",
        "source": "src-a",
        "source_url": "https://example.org/1",
        "status": "approved",
        "last_updated": WHEN.isoformat(),
        "content": "text",
        "metadata": None,
    }
    at = AppTest.from_file(PAGE, default_timeout=_RUN_TIMEOUT)
    at.session_state["documents_user"] = "u1"
    at.session_state["user"] = {"id": "u1", "role": role, "email": "u@x.com"}
    if picked:
        at.run()
        at.selectbox(key="documents_pick").set_value("id1")
    else:
        at.query_params["document"] = "id1"
    at.run()
    assert not at.exception
    return at


@pytest.fixture
def _stop_patches() -> Iterator[None]:
    yield
    patch.stopall()


def _other() -> FoundDocument:
    return FoundDocument("id9", "Other law", "src-b", "https://example.org/9", WHEN)


@pytest.mark.usefixtures("_stop_patches")
def test_similar_documents_are_read_only_when_asked_and_open(env: Env) -> None:
    at = _similar_page(env, (_other(),))
    assert env.links == []
    at.toggle(key="documents_similar").set_value(True).run()
    assert env.links == ["id1"]
    assert "1. Other law (src-b)" in _texts(at)
    at.button(key="documents_similar_id1_id9").click().run()
    assert at.query_params["document"] == "id9"


@pytest.mark.usefixtures("_stop_patches")
@pytest.mark.parametrize(
    ("result", "message"),
    [
        ((), "No similar documents found."),
        (RuntimeError(SECRET), "Similar documents cannot be read now."),
    ],
)
def test_similar_documents_empty_and_failed(env: Env, result: Any, message: str) -> None:
    at = _similar_page(env, result)
    at.toggle(key="documents_similar").set_value(True).run()
    assert not at.exception
    assert message in _texts(at)
    assert not any(SECRET in text for text in _texts(at))


@pytest.mark.usefixtures("_stop_patches")
@pytest.mark.parametrize("role", ["user", "admin"])
def test_similar_documents_of_a_picked_document(env: Env, role: str) -> None:
    at = _similar_page(env, (_other(),), role=role, picked=True)
    at.toggle(key="documents_similar").set_value(True).run()
    assert not at.exception
    assert env.links == ["id1"]
    assert "1. Other law (src-b)" in _texts(at)


@pytest.mark.usefixtures("_stop_patches")
def test_a_changed_list_does_not_open_another_document(env: Env) -> None:
    found = [_other(), FoundDocument("id8", "Next law", "src-b", "https://example.org/8", WHEN)]
    at = _similar_page(env, found)
    at.toggle(key="documents_similar").set_value(True).run()
    del found[0]  # it went back to review; the second one moves to the first place
    at.button(key="documents_similar_id1_id9").click().run()
    assert not at.exception
    assert at.query_params["document"] == "id1"


# --- a reader sees approved documents only --------------------------------------------


def test_reader_list_asks_for_approved_only_and_has_no_status_box(env: Env) -> None:
    at = _page(role="user")
    assert "Status" not in [box.label for box in at.selectbox]
    assert [kw["status"] for kw in env.store.list_calls()] == ["approved"]
    sources = [kw for name, kw in env.store.calls if name == "sources"]
    assert sources == [{"approved_only": True}]
    _apply(at)
    assert env.store.list_calls()[-1]["status"] == "approved"


def test_admin_list_keeps_the_status_choice_and_every_status(env: Env) -> None:
    at = _page(role="admin")
    assert "Status" in [box.label for box in at.selectbox]
    assert env.store.list_calls()[-1]["status"] is None
    assert env.store.calls[0] == ("sources", {"approved_only": False})


@pytest.mark.parametrize("by_link", [False, True])
def test_reader_cannot_open_an_unapproved_document(renv: Env, by_link: bool) -> None:
    at = AppTest.from_file(PAGE, default_timeout=_RUN_TIMEOUT)
    at.session_state["user"] = {"id": "u1", "role": "user", "email": "u@x.com"}
    at.session_state["documents_user"] = "u1"
    if by_link:
        at.query_params["document"] = "id1"
    else:
        at.session_state["documents_selected"] = "id1"
    at.run()
    assert not at.exception
    assert [e.value for e in at.error] == [NOT_FOUND]
    assert "body" not in _texts(at)
    assert "Title 1" not in _texts(at)


def test_admin_opens_an_unapproved_document_by_link(renv: Env) -> None:
    at = AppTest.from_file(PAGE, default_timeout=_RUN_TIMEOUT)
    at.session_state["user"] = {"id": "u1", "role": "admin", "email": "a@x.com"}
    at.session_state["documents_user"] = "u1"
    at.query_params["document"] = "id1"
    at.run()
    assert not at.exception
    assert "body" in _texts(at)

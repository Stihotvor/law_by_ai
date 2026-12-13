"""Documents page, list part: list, filters, paging, narrow hint, errors and tenant.

No database. The store is faked one level down (``ui.components.auth._store``) and the
tenant comes from a patched ``get_current_tenant``. The page is not in the navigation
yet, so it runs by ``AppTest.from_file``.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from streamlit.testing.v1 import AppTest

from core.documents import DocumentPage, DocumentSummary
from ui.components.no_access import NO_ACCESS_MESSAGE

PAGE = str(Path(__file__).resolve().parents[3] / "src" / "ui" / "views" / "documents.py")
WHEN = datetime(2026, 1, 2, 3, 4, tzinfo=UTC)
UNREADABLE = "Documents cannot be read now."
BAD_QUERY = "Search text is not valid."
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


@dataclass
class Env:
    store: FakeStore
    tenant: str | None = "tenant-a"
    links: list[Any] = field(default_factory=list)


@pytest.fixture
def env() -> Iterator[Env]:
    state = Env(FakeStore())
    with (
        patch("ui.components.auth._store", lambda: state.store),
        patch("core.security.tenant.get_current_tenant", lambda: state.tenant),
        patch("streamlit.page_link", lambda *a, **k: state.links.append((a, k))),
    ):
        yield state


def _page(*, signed_in: bool = True, page: int | None = None) -> AppTest:
    at = AppTest.from_file(PAGE)
    if signed_in:
        at.session_state["user"] = {"id": "u1", "role": "user", "email": "u@x.com"}
    if page is not None:
        at.session_state["documents_page"] = page
    at.run()
    assert not at.exception
    return at


def _texts(at: AppTest) -> list[str]:
    return [t.value for t in at.text]


def _apply(at: AppTest) -> AppTest:
    at.button(key="FormSubmitter:documents_form-Apply").click()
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
        {"query": "", "source": None, "status": None, "offset": 0, "limit": 20}
    ]


def test_list_shows_caption_and_flash_once(env: Env) -> None:
    at = AppTest.from_file(PAGE)
    at.session_state["user"] = {"id": "u1", "role": "user", "email": "u@x.com"}
    at.session_state["documents_flash"] = "Document approved."
    at.run()
    assert [s.value for s in at.success] == ["Document approved."]
    at.run()
    assert len(at.success) == 0
    assert "Filters: source and status. Legal area filters come later." in [
        c.value for c in at.caption
    ]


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
        "offset": 0,
        "limit": 20,
    }
    assert at.session_state["documents_page"] == 0
    assert at.session_state["documents_selected"] is None
    assert at.session_state["documents_pending"] is None


def test_filter_all_and_blank_search_pass_none_and_empty(env: Env) -> None:
    at = _page()
    at.text_input[0].input("   ")
    at.selectbox[0].select("All")
    at.selectbox[1].select("All")
    _apply(at)
    last = env.store.list_calls()[-1]
    assert (last["query"], last["source"], last["status"]) == ("", None, None)


def test_filter_unknown_stored_source_shows_all_and_passes_none(env: Env) -> None:
    at = AppTest.from_file(PAGE)
    at.session_state["user"] = {"id": "u1", "role": "user", "email": "u@x.com"}
    at.session_state["documents_source"] = "gone"
    at.run()
    assert not at.exception
    assert at.selectbox[0].value == "All"
    assert env.store.list_calls()[-1]["source"] is None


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
    at = AppTest.from_file(PAGE)
    at.session_state["user"] = {"id": "u1", "role": "user", "email": "u@x.com"}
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

"""To approve page: the one list of drafts, waiting documents and marked wordings.

No database. The store is faked one level down (``ui.components.auth._store``), the
procedure repository in memory, and the tenant comes from a patched ``get_current_tenant``.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterator
from dataclasses import replace
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from fakes.procedures import InMemoryProcedureRepository, load_seed_procedures
from streamlit.testing.v1 import AppTest

from core.content_hash import text_digest
from core.documents import DocumentPage, DocumentSummary
from core.law_versions.build import ArticleVersion, StartBasis, Status
from core.law_versions.search import InForce
from core.procedures import (
    ApprovalRefusedError,
    PendingDraft,
    ProcedureNotFoundError,
    ProcedureService,
    ProcedureStoreError,
    RevisionDetail,
    RevisionInfo,
    RevisionState,
)
from core.security import PrincipalRequiredError, RequestPrincipal, set_principal
from plugins.relational_db.postgres import (
    StoreDocumentNotFoundError,
    StoreDocumentTextChangedError,
)
from ui.components.no_access import NO_ACCESS_MESSAGE

PAGE = str(Path(__file__).resolve().parents[3] / "src" / "ui" / "views" / "to_approve.py")
WHEN = datetime(2026, 1, 2, 3, 4, tzinfo=UTC)
# AppTest limit per run: the default 3 s is too short on a loaded machine (parallel gate).
_RUN_TIMEOUT = 30
SECRET = "secret-sql http://internal"  # noqa: S105
GONE = "This item no longer waits for review."
EMPTY = "Nothing waits for approval."
TEXT_CHANGED = "The text of this document changed. Read the new text before you approve it."
APPROVE_SHORTENED = (
    "The page shows only the first 100,000 characters. Your approval covers the full text. "
    "Read the rest at the source first."
)
STORE_ERROR = "Procedure store error. Try again later."
SIGN_IN = "Session expired. Sign in again."

SEED = load_seed_procedures()["pesel"]
VERSION = ArticleVersion(
    "22^1",
    0,
    date(2020, 1, 1),
    date(2021, 1, 1),
    "text",
    Status.REVIEW,
    "DU/2020/1 art. 1",
    StartBasis.PARSED,
    "Kodeks cywilny",
    doubt="DU/2020/1 art. 1: article not found",
)


def _wording(**changes: Any) -> InForce:
    return InForce("DU/1964/93", replace(VERSION, **changes), date(2024, 1, 1), StartBasis.PARSED)


def _draft(slug: str, revision: int, current: int | None = None) -> PendingDraft:
    return PendingDraft(
        slug=slug,
        revision=revision,
        current_revision=current,
        actor="up@x.com",
        created_at=WHEN,
        state=RevisionState.DRAFT,
    )


class Repository(InMemoryProcedureRepository):
    def __init__(self) -> None:
        super().__init__()
        self.drafts: list[PendingDraft] = []
        self.drafts_error: Exception | None = None
        self.content_error: Exception | None = None
        self.approve_error: Exception | None = None
        self.approved: list[tuple[str, int, str]] = []

    def list_drafts(self, limit: int) -> list[PendingDraft]:
        if self.drafts_error is not None:
            raise self.drafts_error
        return self.drafts[:limit]

    def get_revision(self, slug: str, revision: int) -> RevisionDetail | None:
        if self.content_error is not None:
            raise self.content_error
        title = f"Title {revision} <b>"
        return RevisionDetail(
            revision=revision,
            actor="up@x.com",
            created_at=WHEN,
            state=RevisionState.DRAFT,
            procedure=SEED.model_copy(update={"slug": slug, "title": title, "translations": {}}),
        )

    def approve(self, slug: str, revision: int, approver: str) -> RevisionInfo | None:
        if self.approve_error is not None:
            raise self.approve_error
        self.approved.append((slug, revision, approver))
        self.drafts = [d for d in self.drafts if (d.slug, d.revision) != (slug, revision)]
        return RevisionInfo(
            revision=revision,
            actor="up@x.com",
            created_at=WHEN,
            state=RevisionState.APPROVED,
            approved_by=approver,
            approved_at=WHEN,
        )


class Store:
    """Waiting documents, marked wordings and the procedure repository of one test."""

    def __init__(self) -> None:
        self.repo = Repository()
        self.docs: dict[str, dict[str, Any]] = {}
        self.wordings: list[InForce] = []
        self.list_error: Exception | None = None
        self.wordings_error: Exception | None = None
        self.write_error: Exception | None = None
        self.before_write: Callable[[], None] | None = None
        self.area: str | None = None
        self.approved_hash: str | None = None
        self.writes: list[str] = []
        self.list_calls: list[dict[str, Any]] = []
        self.total: int | None = None

    def add_doc(self, doc_id: str = "id1", content: str = "body") -> None:
        self.docs[doc_id] = {
            "id": doc_id,
            "title": f"Title {doc_id}",
            "content": content,
            "source": "src-a",
            "source_url": "https://example.org/a",
            "last_updated": WHEN.isoformat(),
            "metadata": {"k": "v"},
            "status": "needs_review",
        }

    def procedure_repository(self) -> Repository:
        return self.repo

    def law_version_store(self) -> Store:
        return self

    def under_review(self) -> list[InForce]:
        if self.wordings_error is not None:
            raise self.wordings_error
        return self.wordings

    def list_documents(self, **kwargs: Any) -> DocumentPage:
        self.list_calls.append(kwargs)
        if self.list_error is not None:
            raise self.list_error
        waiting = [d for d in self.docs.values() if d["status"] == kwargs["status"]]
        page = waiting[kwargs["offset"] : kwargs["offset"] + kwargs["limit"]]
        rows = tuple(
            DocumentSummary(d["id"], d["title"], d["source"], d["status"], WHEN, False)
            for d in page
        )
        return DocumentPage(rows, self.total if self.total is not None else len(waiting))

    def get_document(self, document_id: str) -> dict[str, Any] | None:
        doc = self.docs.get(document_id)
        return None if doc is None else dict(doc)

    def approve(self, document_id: str, area: str | None = None, *, expected_hash: str) -> None:
        self.writes.append("approve")
        self.area = area
        if self.before_write is not None:
            self.before_write()
        if expected_hash != text_digest(self.docs[document_id]["content"]):
            raise StoreDocumentTextChangedError(document_id)
        if self.write_error is not None:
            raise self.write_error
        self.approved_hash = expected_hash
        self.docs[document_id]["status"] = "approved"

    def reject(self, document_id: str) -> None:
        self.writes.append("reject")
        if self.write_error is not None:
            raise self.write_error
        del self.docs[document_id]


def _fake_current_user() -> dict[str, Any] | None:
    import streamlit as st

    user = st.session_state.get("user")
    if user is None:
        return None
    set_principal(RequestPrincipal(email=user["email"], role=user["role"]))
    return dict(user)


@pytest.fixture
def store() -> Iterator[Store]:
    fake = Store()
    with (
        patch("ui.components.auth._store", lambda: fake),
        patch("ui.components.auth.get_current_user", _fake_current_user),
        patch("core.security.tenant.get_current_tenant", lambda: "tenant-a"),
    ):
        yield fake


def _run(at: AppTest) -> AppTest:
    at.run()
    assert not at.exception
    return at


def _open(role: str = "admin", item: tuple[Any, ...] | None = None, **state: Any) -> AppTest:
    at = AppTest.from_file(PAGE, default_timeout=_RUN_TIMEOUT)
    at.session_state["user"] = {"id": "u1", "role": role, "email": "a@x.com"}
    if item is not None:
        at.session_state["to_approve_open"] = item
    for key, value in state.items():
        at.session_state[key] = value
    return _run(at)


def _document(store: Store) -> AppTest:
    if not store.docs:
        store.add_doc()
    return _open(item=("document", "id1"))


def _click(at: AppTest, key: str) -> AppTest:
    at.button(key=key).click()
    return _run(at)


def _texts(at: AppTest) -> list[str]:
    return [t.value for t in at.text]


def _rows(at: AppTest) -> list[str]:
    return [t for t in _texts(at) if "\n" in t]


def _names(at: AppTest) -> list[str]:
    return [t.split("\n")[0] for t in _rows(at)]


def _filter(at: AppTest) -> list[str]:
    return list(at.button_group[0].options)


def _everything(store: Store) -> None:
    store.repo.drafts = [_draft("pesel", 2, 1)]
    store.add_doc()
    store.wordings = [_wording()]


# --- the list ------------------------------------------------------------------------


def test_one_list_holds_all_three_kinds_with_counts(store: Store) -> None:
    _everything(store)

    at = _open()

    assert [t.value for t in at.title] == ["To approve"]
    assert _filter(at) == ["All (3)", "Procedures (1)", "Documents (1)", "Law wordings (1)"]
    assert _rows(at) == [
        "Title 2 <b>\nProcedure, revision 2",
        "Title id1\nDocument, updated 2026-01-02",
        "Art. 22^1 · Kodeks cywilny\nLaw wording from 2020-01-01, not certain",
    ]
    assert store.list_calls[0]["status"] == "needs_review"
    assert store.writes == []


def test_a_kind_shows_its_rows_only(store: Store) -> None:
    _everything(store)
    at = _open()

    at.button_group[0].set_value("wordings")
    _run(at)

    assert _names(at) == ["Art. 22^1 · Kodeks cywilny"]
    assert any(t.startswith("These wordings are not certain") for t in _texts(at))

    at.button_group[0].set_value("documents")
    _run(at)
    assert _names(at) == ["Title id1"]


def test_nothing_waits(store: Store) -> None:
    at = _open()

    assert _texts(at) == [EMPTY]
    assert _filter(at)[0] == "All (0)"


def test_the_wording_warning_stays_when_none_is_marked(store: Store) -> None:
    at = _open()

    at.button_group[0].set_value("wordings")
    _run(at)

    texts = _texts(at)
    assert any(t.startswith("These wordings are not certain") for t in texts)
    assert "No stored wording is marked for review." in texts


def test_paging_runs_across_the_kinds_and_clamps(store: Store) -> None:
    store.repo.drafts = [_draft(f"d{n}", 1) for n in range(15)]
    for n in range(15):
        store.add_doc(f"id{n}")
    store.wordings = [_wording(valid_from=date(2000 + n, 1, 1)) for n in range(15)]

    at = _open()
    assert len(_rows(at)) == 20
    assert _names(at)[14:16] == ["Title 1 <b>", "Title id0"]
    _click(at, "to_approve_next")
    assert _names(at)[:1] == ["Title id5"]
    assert len(_rows(at)) == 20
    assert _names(at)[10] == "Art. 22^1 · Kodeks cywilny"
    _click(at, "to_approve_next")
    assert "Page 3 of 3." in _texts(at)
    assert len(_rows(at)) == 5
    store.wordings = []
    _run(at)
    assert "Page 2 of 2." in _texts(at)


def test_the_draft_cap_is_shown(store: Store) -> None:
    store.repo.drafts = [_draft(f"d{n}", 1) for n in range(101)]

    assert _filter(_open())[:2] == ["All (100+)", "Procedures (100+)"]


def test_documents_past_the_offset_limit_are_not_asked_for(store: Store) -> None:
    store.total = 20000
    store.wordings = [_wording()]

    at = _open(to_approve_page=500)

    assert _names(at) == ["Art. 22^1 · Kodeks cywilny"]
    assert all(call["offset"] <= 10000 for call in store.list_calls)


def test_a_draft_without_content_is_named_by_its_slug(store: Store) -> None:
    store.repo.drafts = [_draft("pesel", 2)]
    store.repo.content_error = ProcedureStoreError("secret_sql")

    assert _names(_open()) == ["pesel"]


@pytest.mark.parametrize(
    ("broken", "text"),
    [
        ("drafts", "Could not load the drafts."),
        ("documents", "Documents cannot be read now."),
        ("wordings", "The law texts cannot be read now. Try again later."),
    ],
)
def test_one_failed_read_keeps_the_other_kinds(
    store: Store, broken: str, text: str, caplog: pytest.LogCaptureFixture
) -> None:
    _everything(store)
    error = RuntimeError(SECRET)
    if broken == "drafts":
        store.repo.drafts_error = error
    elif broken == "documents":
        store.list_error = error
    else:
        store.wordings_error = error

    with caplog.at_level(logging.DEBUG):
        at = _open()

    assert [e.value for e in at.error] == [text]
    assert len(_rows(at)) == 2
    assert _filter(at)[0] == "All (2)"
    assert "secret-sql" not in caplog.text


def test_no_empty_note_when_a_read_failed(store: Store) -> None:
    store.wordings_error = RuntimeError(SECRET)

    assert EMPTY not in _texts(_open())


def test_without_a_tenant_there_are_no_documents(store: Store) -> None:
    _everything(store)
    with patch("core.security.tenant.get_current_tenant", lambda: None):
        at = _open()
        assert len(_rows(at)) == 2
        assert store.list_calls == []
        opened = _open(item=("document", "id1"))
        assert GONE in _texts(opened)


def test_a_lost_session_stops_with_sign_in(store: Store) -> None:
    store.repo.drafts_error = PrincipalRequiredError("secret_sql")

    at = _open()

    assert [e.value for e in at.error] == [SIGN_IN]
    assert not at.button_group


def test_a_user_is_refused_before_any_read(store: Store) -> None:
    _everything(store)

    at = _open("user")

    assert [w.value for w in at.warning] == [NO_ACCESS_MESSAGE]
    assert store.list_calls == []


def test_another_user_does_not_see_the_open_item(store: Store) -> None:
    store.add_doc()

    at = _open(item=("document", "id1"), to_approve_user="u2")

    assert "to_approve_open" not in at.session_state
    assert "body" not in _texts(at)


def test_review_opens_the_item_and_back_returns(store: Store) -> None:
    _everything(store)
    at = _open()

    _click(at, "to_approve_open document id1")
    assert "body" in _texts(at)
    assert not at.button_group
    _click(at, "to_approve_back")
    assert len(_rows(at)) == 3


def test_the_last_document_page_stops_at_the_offset_limit(store: Store) -> None:
    store.repo.drafts = [_draft(f"d{n}", 1) for n in range(5)]
    store.total = 20000
    store.wordings = [_wording()]

    _open(to_approve_page=500)

    assert store.list_calls[-1]["offset"] + store.list_calls[-1]["limit"] <= 10000


def test_a_store_failure_on_a_document_shows_a_fixed_text(store: Store) -> None:
    with patch("ui.components.auth._store", side_effect=RuntimeError(SECRET)):
        at = _open(item=("document", "id1"))

    assert [e.value for e in at.error] == ["Documents cannot be read now."]


# --- a procedure draft ---------------------------------------------------------------


def _draft_view(store: Store, current: int | None = 1) -> AppTest:
    store.repo.drafts = [_draft("pesel", 2, current)]
    return _open(item=("procedure", "pesel", 2))


def _approve_button(at: AppTest) -> Any:
    return next((b for b in at.button if b.label == "Approve draft"), None)


def _press_approve(at: AppTest) -> AppTest:
    _approve_button(at).click()
    return _run(at)


def test_a_draft_shows_content_changes_and_history(store: Store) -> None:
    at = _draft_view(store)

    assert [c.language for c in at.code] == ["yaml"]
    assert "title: Title 2 <b>" in at.code[0].value
    assert "Changes from the current revision 1:" in [c.value for c in at.caption]
    assert "History" in [s.value for s in at.subheader]
    assert _approve_button(at).proto.type == "primary"


def test_a_new_procedure_has_no_diff(store: Store) -> None:
    at = _draft_view(store, current=None)

    assert not [c for c in at.caption if c.value.startswith("Changes from")]


def test_an_approval_returns_to_the_list_with_a_message(store: Store) -> None:
    at = _press_approve(_draft_view(store))

    assert store.repo.approved == [("pesel", 2, "a@x.com")]
    assert [s.value for s in at.success] == ["pesel: revision 2 approved"]
    assert EMPTY in _texts(at)
    assert [s.value for s in at.run().success] == []


def test_a_click_after_a_change_shows_the_new_content_first(store: Store) -> None:
    at = _draft_view(store)
    store.repo.drafts = [_draft("pesel", 2, None)]

    _press_approve(at)

    assert store.repo.approved == []
    assert [s.value for s in _press_approve(at).success] == ["pesel: revision 2 approved"]


def test_a_draft_that_is_gone_says_so(store: Store) -> None:
    at = _open(item=("procedure", "pesel", 9))

    assert GONE in _texts(at)
    assert _approve_button(at) is None


@pytest.mark.parametrize("failed", ["get_revision", "diff_revisions"])
def test_no_approval_when_the_review_did_not_load(store: Store, failed: str) -> None:
    with patch.object(ProcedureService, failed, side_effect=ProcedureStoreError("secret_sql")):
        at = _draft_view(store)

    assert "Could not load the revision." in [e.value for e in at.error]
    assert _approve_button(at) is None


@pytest.mark.parametrize(
    ("error", "shown"),
    [
        (ProcedureStoreError("secret_sql"), STORE_ERROR),
        (ProcedureNotFoundError(), "This draft no longer exists."),
        (ApprovalRefusedError(), "You may not approve this draft. Ask another admin."),
        (PrincipalRequiredError("secret_sql"), SIGN_IN),
    ],
)
def test_failed_draft_approval_shows_a_fixed_text(
    store: Store, error: Exception, shown: str, caplog: pytest.LogCaptureFixture
) -> None:
    at = _draft_view(store)
    store.repo.approve_error = error

    _press_approve(at)

    assert [e.value for e in at.error] == [shown]
    assert len(at.success) == 0
    assert "secret_sql" not in caplog.text


# --- a document ----------------------------------------------------------------------


def _new_text(store: Store, body: str = "new body") -> None:
    store.docs["id1"]["content"] = body


def _warnings(at: AppTest) -> list[str]:
    return [w.value for w in at.warning]


def test_approve_asks_for_the_area_and_returns_to_the_list(store: Store) -> None:
    at = _document(store)
    assert at.button(key="to_approve_approve").proto.type == "primary"

    _click(at, "to_approve_approve")
    assert "Approve this document?" in _texts(at)
    assert store.writes == []
    box = at.selectbox(key="to_approve_area")
    assert box.options == ["Not set", "Family", "Child care", "Taxes", "Anti-discrimination"]
    box.set_value("taxes")
    _click(at, "to_approve_confirm")

    assert (store.writes, store.area) == (["approve"], "taxes")
    assert store.approved_hash == text_digest("body")
    assert [s.value for s in at.success] == ["Document approved."]
    assert EMPTY in _texts(at)


def test_reject_confirms_then_deletes(store: Store) -> None:
    at = _document(store)

    _click(at, "to_approve_reject")
    assert "Reject this document? The document is deleted." in _texts(at)
    assert "to_approve_area" not in [b.key for b in at.selectbox]
    _click(at, "to_approve_confirm")

    assert store.writes == ["reject"]
    assert [s.value for s in at.success] == ["Document rejected."]


def test_cancel_writes_nothing(store: Store) -> None:
    at = _document(store)
    _click(at, "to_approve_reject")

    _click(at, "to_approve_cancel")

    assert store.writes == []
    assert "to_approve_confirm" not in [b.key for b in at.button]


@pytest.mark.parametrize("action", ["approve", "reject"])
@pytest.mark.parametrize("change", ["approved", "deleted"])
def test_a_document_that_stopped_waiting_is_not_written(
    store: Store, action: str, change: str
) -> None:
    at = _document(store)
    _click(at, f"to_approve_{action}")
    if change == "approved":
        store.docs["id1"]["status"] = "approved"
    else:
        del store.docs["id1"]

    _click(at, "to_approve_confirm")

    assert store.writes == []
    assert GONE in _texts(at)
    assert len(at.success) == 0


def test_text_changed_before_approve_ignores_the_click(store: Store) -> None:
    at = _document(store)
    _new_text(store)

    _click(at, "to_approve_approve")

    assert _warnings(at) == [TEXT_CHANGED]
    assert "new body" in _texts(at)
    assert "to_approve_confirm" not in [b.key for b in at.button]
    _click(at, "to_approve_approve")
    _click(at, "to_approve_confirm")
    assert store.approved_hash == text_digest("new body")


def test_text_changed_before_confirm_drops_the_approval(store: Store) -> None:
    store.add_doc(content="a" * 100000 + "old end")
    at = _document(store)
    _click(at, "to_approve_approve")
    assert _warnings(at) == [APPROVE_SHORTENED]
    _new_text(store, "a" * 100000 + "new end")

    _click(at, "to_approve_confirm")

    assert _warnings(at) == [TEXT_CHANGED]
    assert store.writes == []


def test_text_changed_during_the_write_shows_the_new_text(store: Store) -> None:
    at = _document(store)
    _click(at, "to_approve_approve")
    store.before_write = lambda: _new_text(store)

    _click(at, "to_approve_confirm")

    assert _warnings(at) == [TEXT_CHANGED]
    assert "new body" in _texts(at)
    assert store.approved_hash is None


def test_text_changed_keeps_an_open_reject(store: Store) -> None:
    at = _document(store)
    _click(at, "to_approve_reject")
    _new_text(store)

    _click(at, "to_approve_confirm")

    assert store.writes == ["reject"]


@pytest.mark.parametrize("action", ["approve", "reject"])
@pytest.mark.parametrize(
    ("error", "text"),
    [
        (PrincipalRequiredError(SECRET), SIGN_IN),
        (StoreDocumentNotFoundError(SECRET), "Document not found."),
        (RuntimeError(SECRET), "The review action failed. Try again later."),
    ],
)
def test_failed_review_shows_a_fixed_text(
    store: Store, action: str, error: Exception, text: str, caplog: pytest.LogCaptureFixture
) -> None:
    at = _document(store)
    store.write_error = error
    _click(at, f"to_approve_{action}")

    with caplog.at_level(logging.DEBUG):
        _click(at, "to_approve_confirm")

    assert [e.value for e in at.error] == [text]
    assert "secret-sql" not in caplog.text
    assert len(at.success) == 0


def test_an_unreadable_document_shows_a_fixed_text(store: Store) -> None:
    def boom(document_id: str) -> None:
        raise RuntimeError(SECRET)

    store.get_document = boom  # type: ignore[method-assign, assignment]

    at = _open(item=("document", "id1"))

    assert [e.value for e in at.error] == ["Documents cannot be read now."]


# --- a law wording -------------------------------------------------------------------


def _wording_view(store: Store, item: InForce) -> AppTest:
    store.wordings = [item]
    version = item.version
    key = ("wording", item.law_key, version.article, version.position)
    return _open(item=(*key, version.valid_from.isoformat()))


def _links(at: AppTest) -> dict[str, str]:
    return {e.proto.label: e.proto.url for e in at.get("link_button")}


def test_a_wording_can_be_read_not_approved(store: Store) -> None:
    at = _wording_view(store, _wording())

    texts = _texts(at)
    for line in (
        "Law: Kodeks cywilny",
        "Article: 22^1",
        "Start: 2020-01-01",
        "End: 2020-12-31",
        "Why: DU/2020/1 art. 1: article not found",
        "Set by: DU/2020/1 art. 1",
        "The source is: Amending act DU/2020/1. No consolidated text loaded has this wording.",
    ):
        assert line in texts
    assert _links(at) == {
        "Open official source": "https://api.sejm.gov.pl/eli/acts/DU/2020/1/text.html",
        "Read on that day": "law?law=DU%2F1964%2F93&article=22%5E1&date=2020-01-01",
    }
    assert [b.key for b in at.button] == ["to_approve_back"]


def test_unknown_dates_reason_and_source_are_not_guessed(store: Store) -> None:
    old = _wording(
        valid_from=date(1940, 1, 1),
        start_basis=StartBasis.UNKNOWN,
        law_title="",
        source="",
        doubt="",
    )
    at = _wording_view(store, InForce(old.law_key, old.version, old.known_until, None))

    assert "Start: already on 1940-01-01" in _texts(at)
    assert "End: not known" in _texts(at)
    assert "Why: Not recorded until the next update" in _texts(at)
    assert _links(at) == {}


def test_a_wording_with_no_text_has_no_source_link(store: Store) -> None:
    at = _wording_view(store, _wording(text=None))

    assert "The source is: No text is stored for this wording." in _texts(at)
    assert "Open official source" not in _links(at)


def test_a_wording_that_is_gone_says_so(store: Store) -> None:
    at = _open(item=("wording", "DU/1964/93", "1", 0, "2020-01-01"))

    assert GONE in _texts(at)

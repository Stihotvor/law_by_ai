"""Streamlit procedures page: guard, upload form, result, history and the error map.

No database: ``core.procedures.ProcedureService`` is replaced with a fake service
and ``ui.components.auth._store`` (behind ``get_store``) with a fake store.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from fakes.procedures import InMemoryProcedureRepository
from streamlit.testing.v1 import AppTest

from core.procedures import (
    MAX_YAML_BYTES,
    ApprovalRefusedError,
    ImportResult,
    PendingDraft,
    Procedure,
    ProcedureNotFoundError,
    ProcedureService,
    ProcedureStoreError,
    ProcedureSummary,
    ProcedureValidationError,
    RevisionDetail,
    RevisionInfo,
    RevisionState,
)
from core.procedures.parse import parse_procedure_yaml
from core.security import PrincipalRequiredError, RequestPrincipal, set_principal
from plugins.relational_db.schema_check import SchemaNotAtHeadError
from ui.components.checklist import procedure_markdown

SRC = Path(__file__).resolve().parents[3] / "src"
PAGE = str(SRC / "ui" / "views" / "procedures.py")
APP = str(SRC / "ui" / "app.py")
STORE_ERROR = "Procedure store error. Try again later."
HISTORY_ERROR = "Could not load the revision history."
SIGN_IN = "Session expired. Sign in again."
SIZE_ERROR = f"File is too large. The limit is {MAX_YAML_BYTES // 1024} KiB."
WHEN = datetime(2026, 1, 2, 3, 4, tzinfo=UTC)


@dataclass
class FakeService:
    """Stand-in for ``ProcedureService``: records calls and raises configured errors."""

    result: ImportResult = field(
        default_factory=lambda: ImportResult(
            slug="pesel", revision=1, state=RevisionState.DRAFT, changed=True
        )
    )
    import_error: Exception | None = None
    history_error: Exception | None = None
    history: list[RevisionInfo] = field(
        default_factory=lambda: [
            RevisionInfo(
                revision=1, actor="admin@x.com", created_at=WHEN, state=RevisionState.DRAFT
            )
        ]
    )
    summaries: list[ProcedureSummary] = field(default_factory=list)
    list_error: Exception | None = None
    imported: list[tuple[bytes, str]] = field(default_factory=list)
    history_calls: list[str] = field(default_factory=list)
    repos: list[object] = field(default_factory=list)

    def __call__(self, repo: object) -> FakeService:
        self.repos.append(repo)
        return self

    def import_procedure_bytes(self, data: bytes, *, source: str) -> ImportResult:
        self.imported.append((data, source))
        if self.import_error is not None:
            raise self.import_error
        return self.result

    def list_procedures(self) -> list[ProcedureSummary]:
        if self.list_error is not None:
            raise self.list_error
        return self.summaries

    def get_procedure(self, slug: str) -> Procedure | None:
        return None

    def list_drafts(self) -> list[PendingDraft]:
        return []

    def list_revisions(self, slug: str) -> list[RevisionInfo]:
        self.history_calls.append(slug)
        if self.history_error is not None:
            raise self.history_error
        return self.history


class FakeStore:
    """Fake ``PostgreSQLStore``: hands out a repository sentinel or raises."""

    def __init__(self) -> None:
        self.repo = object()
        self.error: Exception | None = None

    def procedure_repository(self) -> object:
        if self.error is not None:
            raise self.error
        return self.repo


@pytest.fixture
def store() -> FakeStore:
    return FakeStore()


@pytest.fixture
def service(store: FakeStore) -> Iterator[FakeService]:
    fake = FakeService()
    with (
        patch("core.procedures.ProcedureService", fake),
        patch("ui.components.auth._store", lambda: store),
    ):
        yield fake


def _fake_current_user() -> dict[str, Any] | None:
    """Return the session user set by ``_page`` and set its principal; None without a session."""
    import streamlit as st

    user = st.session_state.get("user")
    if user is None:
        return None
    set_principal(RequestPrincipal(email="admin@x.com", role=user["role"]))
    return dict(user)


@pytest.fixture(autouse=True)
def fake_auth() -> Iterator[None]:
    with patch("ui.components.auth.get_current_user", _fake_current_user):
        yield


def _page(role: str | None = "admin") -> AppTest:
    """Run the page as *role*; ``None`` means no session."""
    at = AppTest.from_file(PAGE)
    if role is not None:
        at.session_state["user"] = {"role": role, "email": "admin@x.com"}
    return at.run()


def _upload(
    at: AppTest, data: bytes = b"slug: pesel\n", name: str = "pesel.yaml", *, click: bool = True
) -> AppTest:
    at.file_uploader[0].set_value((name, data, "application/x-yaml"))
    next(b for b in at.button if b.label == "Import procedure").click()
    return at.run() if click else at


def test_upload_box_is_empty_after_an_import(service: FakeService) -> None:
    at = _upload(_page())
    assert service.imported
    assert at.file_uploader[0].value is None


def test_upload_box_keeps_a_refused_file(service: FakeService) -> None:
    service.import_error = ProcedureValidationError("pesel.yaml", None, "slug missing")
    at = _upload(_page())
    assert at.file_uploader[0].value is not None


def _all_text(at: AppTest) -> str:
    elements = [*at.markdown, *at.text, *at.error, *at.success, *at.warning, *at.caption, *at.code]
    return " ".join(str(e.value) for e in elements)


# --- guard ----------------------------------------------------------------------


def test_unsigned_visitor_is_stopped(login_env: object) -> None:
    factory = MagicMock()
    with patch("core.procedures.ProcedureService", factory):
        at = _page(None)
    factory.assert_not_called()
    assert len(at.file_uploader) == 0
    assert len(at.dataframe) == 0


def test_admin_sees_form_and_service_gets_the_repository(
    service: FakeService, store: FakeStore
) -> None:
    at = _page()
    assert not at.exception
    assert len(at.file_uploader) == 1
    assert any(b.label == "Import procedure" for b in at.button)
    assert service.imported == []


# --- results --------------------------------------------------------------------


def test_valid_upload_shows_result_and_history(service: FakeService, store: FakeStore) -> None:
    at = _upload(_page())
    assert not at.exception
    assert service.imported == [(b"slug: pesel\n", "pesel.yaml")]
    assert service.repos
    assert all(repo is store.repo for repo in service.repos)
    text = _all_text(at)
    assert "pesel" in text
    assert "revision 1" in text
    assert "new draft" in text
    assert service.history_calls == ["pesel"]
    table = at.dataframe[0].value
    assert list(table.columns) == [
        "Revision",
        "State",
        "Actor",
        "Time",
        "Approved by",
        "Approved at",
    ]
    assert table["Actor"].tolist() == ["admin@x.com"]
    assert "2026-01-02" in str(table["Time"].tolist()[0])


def test_identical_upload_shows_unchanged(service: FakeService) -> None:
    service.result = ImportResult(
        slug="pesel", revision=3, state=RevisionState.APPROVED, changed=False
    )
    at = _upload(_page())
    text = _all_text(at)
    assert "unchanged" in text
    assert "revision 3" in text
    assert "new draft" not in text


def test_empty_history_shows_a_note(service: FakeService) -> None:
    service.history = []
    at = _upload(_page())
    assert not at.exception
    assert len(at.dataframe) == 0
    assert "No revisions" in _all_text(at)


def test_no_upload_selected_asks_for_a_file(service: FakeService) -> None:
    at = _page()
    next(b for b in at.button if b.label == "Import procedure").click()
    at.run()
    assert service.imported == []
    assert [w.value for w in at.warning] == ["Choose a YAML file first."]


# --- error map ------------------------------------------------------------------


def test_step_error_shows_key_and_reason_as_plain_text(service: FakeService) -> None:
    service.import_error = ProcedureValidationError("pesel.yaml", "register-office", "title needed")
    at = _upload(_page())
    assert [t.value for t in at.text] == ["step register-office: title needed"]
    assert len(at.error) == 1
    assert "pesel.yaml" not in _all_text(at)
    assert len(at.dataframe) == 0


def test_procedure_level_error_has_no_step_name(service: FakeService) -> None:
    service.import_error = ProcedureValidationError("pesel.yaml", None, "slug missing")
    at = _upload(_page())
    assert [t.value for t in at.text] == ["procedure: slug missing"]
    assert "step" not in _all_text(at)


def test_reason_is_not_rendered_as_markdown(service: FakeService) -> None:
    service.import_error = ProcedureValidationError("f", "k", "[x](http://evil) **b**")
    at = _upload(_page())
    assert not any("evil" in str(m.value) for m in at.markdown)
    assert "evil" in at.text[0].value


def test_oversize_file_is_rejected_before_read(service: FakeService) -> None:
    with patch(
        "streamlit.runtime.uploaded_file_manager.UploadedFile.getvalue", autospec=True
    ) as getvalue:
        at = _upload(_page(), b"x" * (MAX_YAML_BYTES + 1))
    assert [e.value for e in at.error] == [SIZE_ERROR]
    getvalue.assert_not_called()
    assert service.imported == []


def test_non_utf8_error_shows_reason_without_content(service: FakeService) -> None:
    service.import_error = ProcedureValidationError("a.yaml", None, "file is not valid UTF-8")
    at = _upload(_page(), b"\xff\xfeSECRETBYTES", "a.yaml")
    assert "file is not valid UTF-8" in _all_text(at)
    assert "SECRETBYTES" not in _all_text(at)


@pytest.mark.parametrize(
    "error", [ProcedureStoreError("INSERT secret_sql"), ValueError("secret_sql")]
)
def test_store_error_shows_generic_message(
    service: FakeService, error: Exception, caplog: pytest.LogCaptureFixture
) -> None:
    service.import_error = error
    at = _upload(_page())
    assert [e.value for e in at.error] == [STORE_ERROR]
    assert "secret_sql" not in _all_text(at)
    logged = " ".join(r.getMessage() for r in caplog.records)
    assert type(error).__name__ in logged
    assert "secret_sql" not in logged


@pytest.mark.parametrize(
    "error", [SchemaNotAtHeadError("abc", "def"), RuntimeError("abc"), OSError("abc")]
)
def test_wiring_error_shows_generic_message(
    service: FakeService,
    store: FakeStore,
    error: Exception,
    caplog: pytest.LogCaptureFixture,
) -> None:
    store.error = error
    at = _page()
    assert [e.value for e in at.error] == [STORE_ERROR]
    assert "abc" not in _all_text(at)
    assert service.imported == []
    logged = " ".join(r.getMessage() for r in caplog.records)
    assert type(error).__name__ in logged
    assert "abc" not in logged


def test_session_lost_shows_sign_in_and_stops(service: FakeService) -> None:
    service.import_error = PrincipalRequiredError("no admin")
    at = _upload(_page())
    assert [e.value for e in at.error] == [SIGN_IN]
    assert service.history_calls == []


def test_session_lost_in_history_shows_sign_in_and_stops(service: FakeService) -> None:
    service.history_error = PrincipalRequiredError("no admin")
    at = _upload(_page())
    assert service.imported == [(b"slug: pesel\n", "pesel.yaml")]
    assert [e.value for e in at.error] == [SIGN_IN]
    assert len(at.dataframe) == 0


def test_history_failure_keeps_the_result(service: FakeService) -> None:
    service.history_error = ProcedureStoreError("boom")
    at = _upload(_page())
    text = _all_text(at)
    assert "revision 1" in text
    assert "new draft" in text
    assert [e.value for e in at.error] == [HISTORY_ERROR]


# --- registration in app.py -----------------------------------------------------


def _titles(role: str) -> list[str]:
    pages: list[Any] = []
    real = __import__("streamlit").navigation

    def spy(items: list[Any], **kwargs: Any) -> Any:
        pages.extend(items)
        return real(items, **kwargs)

    at = AppTest.from_file(APP)
    user = {"id": "u-1", "tenant_id": "t-1", "email": "a@x.com", "role": role}
    with (
        patch("streamlit.navigation", spy),
        patch("config.settings.get_settings", MagicMock()),
        patch("ui.components.auth.CookieModel", MagicMock()),
        patch("ui.components.auth.current_user", lambda cookie: user),
        patch("ui.components.auth.set_current_tenant"),
        patch("ui.components.health_status._cached_health", lambda: {"status": "ok"}),
        patch("ui.components.health_status._cached_model_health", lambda: {"status": "ok"}),
    ):
        at.run()
    return [p.title for p in pages if p.visibility == "visible"]


@pytest.mark.parametrize("role", ["admin", "user"])
def test_every_role_menu_has_procedures_page(role: str) -> None:
    assert "Procedures" in _titles(role)


# --- reader view ----------------------------------------------------------------

DATA = Path(__file__).resolve().parents[3] / "data" / "procedures"
TODAY = datetime(2027, 1, 2, tzinfo=UTC).date()
NOTICE = (
    "These procedures were drafted by an AI. A legal professional may not have checked them. "
    "Verify with the office before you act."
)


class SavingRepository(InMemoryProcedureRepository):
    """In-memory repository whose `save` bumps the revision of a changed procedure.

    ``items`` is what readers get. A draft goes to ``newest`` only.
    """

    def __init__(self, items: dict[str, Procedure] | None = None, **kw: Any) -> None:
        super().__init__(items, **kw)
        self.revisions: dict[str, int] = dict.fromkeys(self.items, 1)
        self.newest = dict(self.items)
        self.history_calls = 0
        self.listed = 1
        self.content_calls: list[tuple[str, int]] = []
        self.content_error: Exception | None = None
        self.drafts: list[PendingDraft] = []
        self.drafts_error: Exception | None = None
        self.approved: list[tuple[str, int, str]] = []
        self.approve_error: Exception | None = None
        self.flags: list[bool] = []

    def save(
        self,
        procedure: Procedure,
        actor: str,
        *,
        only_if_owner: bool = False,
        approved: bool = False,
    ) -> ImportResult:
        self.flags.append(only_if_owner)
        changed = self.newest.get(procedure.slug) != procedure
        self.newest[procedure.slug] = procedure
        if approved:
            self.items[procedure.slug] = procedure
        rev = self.revisions.get(procedure.slug, 0) + (1 if changed else 0)
        self.revisions[procedure.slug] = rev
        return ImportResult(
            slug=procedure.slug,
            revision=rev,
            state=RevisionState.APPROVED if approved else RevisionState.DRAFT,
            changed=changed,
        )

    def list_revisions(self, slug: str, limit: int) -> list[RevisionInfo]:
        self.history_calls += 1
        return [
            RevisionInfo(
                revision=number, actor="admin@x.com", created_at=WHEN, state=RevisionState.APPROVED
            )
            for number in range(self.listed, 0, -1)
        ]

    def list_drafts(self, limit: int) -> list[PendingDraft]:
        if self.drafts_error is not None:
            raise self.drafts_error
        return self.drafts[:limit]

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

    def get_revision(self, slug: str, revision: int) -> RevisionDetail | None:
        """Every revision holds the current content, with the title "Title <revision>"."""
        self.content_calls.append((slug, revision))
        if self.content_error is not None:
            raise self.content_error
        title = f"Title {min(revision, 2)} <b>"
        return RevisionDetail(
            revision=revision,
            actor="admin@x.com",
            created_at=WHEN,
            state=RevisionState.APPROVED,
            procedure=self.newest[slug].model_copy(update={"title": title}),
        )


def _seed() -> dict[str, Procedure]:
    files = sorted(DATA.glob("*.yaml"))
    parsed = [parse_procedure_yaml(f.read_text("utf-8"), TODAY, source=f.name) for f in files]
    return {p.slug: p for p in parsed}


@pytest.fixture
def repo(store: FakeStore) -> Iterator[SavingRepository]:
    repository = SavingRepository(_seed())
    store.repo = repository
    with (
        patch("ui.components.auth._store", lambda: store),
        patch(
            "core.procedures.ProcedureService", lambda r: ProcedureService(r, today=lambda: TODAY)
        ),
    ):
        yield repository


def _step_texts(at: AppTest) -> list[str]:
    return [str(t.value) for t in at.text]


def test_user_reads(repo: SavingRepository) -> None:
    at = _page("user")
    assert not at.exception
    table = at.dataframe[0].value
    assert len(table) == 3
    assert list(table.columns) == ["Title", "Slug", "Revision", "Updated"]
    assert table["Revision"].tolist() == [1, 1, 1]
    assert len(at.file_uploader) == 0
    assert len(at.dataframe) == 1
    assert repo.history_calls == 0


@pytest.mark.parametrize("role", ["user", "admin"])
def test_notice_is_shown(repo: SavingRepository, role: str) -> None:
    at = _page(role)
    assert NOTICE in [c.value for c in at.caption]


def test_steps_shown(repo: SavingRepository) -> None:
    at = _page("user")
    step = repo.items[str(at.selectbox[0].value)].steps[0]
    texts = _step_texts(at)
    assert step.text in texts
    assert f"Office note: {step.verify_with_office}" in texts
    assert f"Last checked: {step.last_checked.isoformat()}" in texts
    assert any(f"]({step.source_url}" in str(m.value) for m in at.markdown)
    assert all(str(m.value).count("https://") <= 1 for m in at.markdown)


def test_admin_view(repo: SavingRepository) -> None:
    at = _page("admin")
    assert not at.exception
    assert len(at.dataframe[0].value) == 3
    assert len(at.file_uploader) == 1
    assert repo.history_calls == 1
    assert list(at.dataframe[1].value.columns) == [
        "Revision",
        "State",
        "Actor",
        "Time",
        "Approved by",
        "Approved at",
    ]


def test_upload_raises_revision(repo: SavingRepository) -> None:
    slug = "pesel"
    changed = (
        (DATA / "pesel.yaml").read_text("utf-8").replace("PESEL number for", "PESEL numbers for", 1)
    )
    at = _page("admin")
    at.file_uploader[0].set_value(("pesel.yaml", changed.encode(), "application/x-yaml"))
    next(b for b in at.button if b.label == "Import procedure").click()
    at.run()
    assert repo.revisions[slug] == 2
    assert any("pesel: revision 2" in str(s.value) for s in at.success)


def test_empty_list(repo: SavingRepository) -> None:
    repo.items.clear()
    user_page = _page("user")
    assert [c.value for c in user_page.caption] == [NOTICE, "No procedures yet."]
    assert len(user_page.file_uploader) == 0
    admin_page = _page("admin")
    assert "No procedures yet." in [c.value for c in admin_page.caption]
    assert len(admin_page.file_uploader) == 1


def test_missing_slug(repo: SavingRepository) -> None:
    repo.hide = frozenset(repo.items)
    at = _page("user")
    assert [w.value for w in at.warning] == ["Procedure not found."]
    assert not at.exception


def test_store_error_logs_class_only(
    repo: SavingRepository, caplog: pytest.LogCaptureFixture
) -> None:
    repo.fail_list = True
    at = _page("user")
    assert [e.value for e in at.error] == [STORE_ERROR]
    logged = " ".join(r.getMessage() for r in caplog.records)
    assert "ProcedureStoreError" in logged
    assert "down" not in logged


def test_markdown_and_html_stay_plain(repo: SavingRepository) -> None:
    slug = "pesel"
    step = repo.items[slug].steps[0]
    evil = "**bold** <b>x</b> [l](http://evil)"
    repo.items[slug] = repo.items[slug].model_copy(
        update={"steps": (step.model_copy(update={"text": evil}), *repo.items[slug].steps[1:])}
    )
    at = _page("user")
    if str(at.selectbox[0].value) != slug:
        at.selectbox[0].select(slug)
        at.run()
    assert evil in _step_texts(at)
    assert not any("evil" in str(m.value) for m in at.markdown)


def test_qa_019_non_https_link_is_not_a_link(repo: SavingRepository) -> None:
    slug = "pesel"
    step = repo.items[slug].steps[0]
    bad = step.model_copy(update={"source_url": "http://example.pl/x"})
    repo.items[slug] = repo.items[slug].model_copy(
        update={"steps": (bad, *repo.items[slug].steps[1:])}
    )
    at = _page("user")
    if str(at.selectbox[0].value) != slug:
        at.selectbox[0].select(slug)
        at.run()
    assert not any("](http://example.pl/x" in str(m.value) for m in at.markdown)
    assert not any("<a " in str(m.value) for m in at.markdown)


def test_upload_keeps_the_approved_title_in_the_table(repo: SavingRepository) -> None:
    changed = (DATA / "pesel.yaml").read_text("utf-8").replace("PESEL number", "PESEL numbers", 1)
    at = _page("admin")
    at.file_uploader[0].set_value(("pesel.yaml", changed.encode(), "application/x-yaml"))
    next(b for b in at.button if b.label == "Import procedure").click()
    at.run()
    assert any("pesel: revision" in str(s.value) for s in at.success)
    assert repo.newest["pesel"].translations["en"].title.startswith("PESEL numbers")
    titles = at.dataframe[0].value["Title"].tolist()
    assert repo.items["pesel"].translations["en"].title in titles
    assert not any("PESEL numbers" in title for title in titles)


def test_uppercase_https_scheme_is_a_link(repo: SavingRepository) -> None:
    slug = "pesel"
    step = repo.items[slug].steps[0]
    url = "HTTPS://example.pl/x"
    repo.items[slug] = repo.items[slug].model_copy(
        update={"steps": (step.model_copy(update={"source_url": url}), *repo.items[slug].steps[1:])}
    )
    at = _page("user")
    if str(at.selectbox[0].value) != slug:
        at.selectbox[0].select(slug)
        at.run()
    assert any("[Source](HTTPS://example.pl/x)" in str(m.value) for m in at.markdown)


def test_same_title_gets_distinct_labels(repo: SavingRepository) -> None:
    repo.items["pesel-2"] = repo.items["pesel"].model_copy(update={"slug": "pesel-2"})
    at = _page("user")
    labels = [str(o) for o in at.selectbox[0].options]
    assert len(set(labels)) == len(labels)
    assert any(label.endswith("(pesel-2)") for label in labels)


# --- view and diff of old revisions ---------------------------------------------


def _choose(at: AppTest, label: str, revision: int) -> AppTest:
    return next(s for s in at.selectbox if s.label == label).set_value(revision).run()


def _labels(at: AppTest) -> list[str]:
    return [s.label for s in at.selectbox]


def test_history_reads_no_content_until_a_revision_is_chosen(repo: SavingRepository) -> None:
    repo.listed = 3
    at = _page("admin")
    assert _labels(at) == ["Procedure", "Show revision", "Compare revision", "With revision"]
    assert repo.content_calls == []
    assert len(at.code) == 0


def test_admin_views_the_content_of_an_old_revision(repo: SavingRepository) -> None:
    """Scenario: an admin views an old revision."""
    repo.listed = 3
    at = _choose(_page("admin"), "Show revision", 1)
    assert not at.exception
    assert [c.language for c in at.code] == ["yaml"]
    assert "title: Title 1 <b>" in at.code[0].value
    assert repo.items["pesel"].steps[0].text in at.code[0].value
    assert repo.content_calls == [("pesel", 1)]


def _marked(at: AppTest) -> list[str]:
    """The comparisons on the page, as HTML."""
    return [e.proto.body for e in at.get("html") if "lbai-diff" in e.proto.body]


def test_admin_compares_two_revisions(repo: SavingRepository) -> None:
    """Scenario: an admin compares two revisions."""
    repo.listed = 3
    at = _choose(_choose(_page("admin"), "Compare revision", 1), "With revision", 3)
    (marked,) = _marked(at)
    assert "title: Title <del>1</del><ins>2</ins> &lt;b&gt;" in marked
    assert len(at.code) == 0
    assert not any("Title 1" in str(m.value) for m in at.markdown)


def test_equal_content_and_the_same_revision_show_a_note(repo: SavingRepository) -> None:
    repo.listed = 3
    at = _choose(_choose(_page("admin"), "Compare revision", 2), "With revision", 3)
    assert "The two revisions have the same content." in [c.value for c in at.caption]
    at = _choose(at, "With revision", 2)
    assert "Choose two different revisions." in [c.value for c in at.caption]
    assert len(at.code) == 0


def test_one_revision_offers_no_diff(repo: SavingRepository) -> None:
    assert _labels(_page("admin")) == ["Procedure", "Show revision"]


def test_user_gets_no_revision_controls(repo: SavingRepository) -> None:
    repo.listed = 3
    assert _labels(_page("user")) == ["Procedure"]
    assert repo.content_calls == []


@pytest.mark.parametrize(
    ("error", "shown"),
    [
        (ProcedureStoreError("secret_sql"), "Could not load the revision."),
        (ProcedureNotFoundError(), "Could not load the revision."),
        (PrincipalRequiredError("secret_sql"), SIGN_IN),
    ],
)
def test_revision_failure_shows_a_fixed_text(
    repo: SavingRepository, error: Exception, shown: str, caplog: pytest.LogCaptureFixture
) -> None:
    repo.content_error = error
    at = _choose(_page("admin"), "Show revision", 1)
    assert [e.value for e in at.error] == [shown]
    assert "secret_sql" not in _all_text(at) + caplog.text


# --- drafts and approval --------------------------------------------------------


@pytest.fixture
def drafts(repo: SavingRepository) -> SavingRepository:
    """Two drafts: a change of "pesel" (current revision 1) and the new slug "new-one"."""
    repo.newest["new-one"] = repo.items["pesel"].model_copy(update={"slug": "new-one"})
    repo.drafts = [_draft("new-one", 1, None), _draft("pesel", 2, 1)]
    return repo


def _draft(slug: str, revision: int, current: int | None) -> PendingDraft:
    return PendingDraft(
        slug=slug,
        revision=revision,
        current_revision=current,
        actor="up@x.com",
        created_at=WHEN,
        state=RevisionState.DRAFT,
    )


def _review(at: AppTest, label: str) -> AppTest:
    return next(s for s in at.selectbox if s.label == "Review draft").set_value(label).run()


def _approve(at: AppTest) -> AppTest:
    return next(b for b in at.button if b.label == "Approve draft").click().run()


def test_admin_sees_waiting_drafts(drafts: SavingRepository) -> None:
    """Scenario: an upload creates a draft (the page shows it)."""
    at = _page("admin")
    assert not at.exception
    table = at.dataframe[-1].value
    assert table["Slug"].tolist() == ["new-one", "pesel"]
    assert table["Revision"].tolist() == [1, 2]
    assert not any(b.label == "Approve draft" for b in at.button)
    assert drafts.content_calls == []


def test_no_drafts_shows_a_note(repo: SavingRepository) -> None:
    at = _page("admin")
    assert "No drafts wait for approval." in [c.value for c in at.caption]


def test_user_sees_no_drafts(drafts: SavingRepository) -> None:
    at = _page("user")
    assert _labels(at) == ["Procedure"]
    assert len(at.dataframe) == 1
    assert at.subheader.len == 0


def test_review_shows_content_and_changes(drafts: SavingRepository) -> None:
    at = _review(_page("admin"), "pesel, revision 2")
    assert [c.language for c in at.code] == ["yaml"]
    assert "title: Title 2 <b>" in at.code[0].value
    (marked,) = _marked(at)
    assert "<ins>2</ins> &lt;b&gt;" in marked


def test_review_of_a_new_procedure_has_no_diff(drafts: SavingRepository) -> None:
    at = _review(_page("admin"), "new-one, revision 1")
    assert [c.language for c in at.code] == ["yaml"]


def test_approve_calls_the_store_once_and_refreshes(drafts: SavingRepository) -> None:
    """Scenario: an approval makes the draft current."""
    at = _approve(_review(_page("admin"), "pesel, revision 2"))
    assert not at.exception
    assert drafts.approved == [("pesel", 2, "admin@x.com")]
    assert [s.value for s in at.success] == ["pesel: revision 2 approved"]
    assert at.dataframe[-1].value["Slug"].tolist() == ["new-one"]
    assert [s.value for s in at.run().success] == []
    assert len(drafts.approved) == 1


@pytest.mark.parametrize(
    ("error", "shown"),
    [
        (ProcedureStoreError("secret_sql"), STORE_ERROR),
        (ProcedureNotFoundError(), "This draft no longer exists."),
        (ApprovalRefusedError(), "You may not approve this draft. Ask another admin."),
        (PrincipalRequiredError("secret_sql"), SIGN_IN),
    ],
)
def test_failed_approval_shows_a_fixed_text(
    drafts: SavingRepository, error: Exception, shown: str, caplog: pytest.LogCaptureFixture
) -> None:
    at = _review(_page("admin"), "pesel, revision 2")
    drafts.approve_error = error
    at = _approve(at)
    assert [e.value for e in at.error] == [shown]
    assert len(at.success) == 0
    assert "secret_sql" not in _all_text(at) + caplog.text


@pytest.mark.parametrize(
    ("error", "shown"),
    [
        (ProcedureStoreError("secret_sql"), "Could not load the drafts."),
        (PrincipalRequiredError("secret_sql"), SIGN_IN),
    ],
)
def test_failed_draft_list_shows_a_fixed_text(
    drafts: SavingRepository, error: Exception, shown: str, caplog: pytest.LogCaptureFixture
) -> None:
    drafts.drafts_error = error
    at = _page("admin")
    assert [e.value for e in at.error] == [shown]
    assert "secret_sql" not in _all_text(at) + caplog.text


@pytest.mark.parametrize("failed", ["get_revision", "diff_revisions"])
def test_no_approval_when_the_review_did_not_load(drafts: SavingRepository, failed: str) -> None:
    with patch.object(ProcedureService, failed, side_effect=ProcedureStoreError("secret_sql")):
        at = _review(_page("admin"), "pesel, revision 2")
    assert "Could not load the revision." in [e.value for e in at.error]
    assert not any(b.label == "Approve draft" for b in at.button)


def test_an_empty_diff_can_be_approved(drafts: SavingRepository) -> None:
    drafts.drafts = [_draft("pesel", 3, 2)]
    at = _review(_page("admin"), "pesel, revision 3")
    assert "The two revisions have the same content." in [c.value for c in at.caption]
    assert _approve(at).success[0].value == "pesel: revision 3 approved"


@pytest.mark.parametrize("change", ["another revision is current", "the number was reused"])
def test_a_click_after_a_change_shows_the_new_content_first(
    drafts: SavingRepository, change: str
) -> None:
    drafts.drafts = [_draft("pesel", 3, 1)]
    at = _review(_page("admin"), "pesel, revision 3")
    later = WHEN.replace(year=2027)
    new = _draft("pesel", 3, 2) if "current" in change else _draft("pesel", 3, 1)
    if "reused" in change:
        new = new.model_copy(update={"created_at": later})
    drafts.drafts = [new]
    at = _approve(at)
    assert drafts.approved == []
    assert len(at.success) == 0
    assert f"Changes from the current revision {new.current_revision}:" in [
        c.value for c in at.caption
    ]
    assert _approve(at).success[0].value == "pesel: revision 3 approved"


def test_history_of_a_procedure_with_drafts_only(drafts: SavingRepository) -> None:
    drafts.listed = 2
    at = _review(_page("admin"), "new-one, revision 1")
    assert "History of new-one:" in [c.value for c in at.caption]
    at = next(s for s in at.selectbox if s.key == "Show revision new-one").set_value(2).run()
    assert not at.exception
    assert len(at.code) == 2
    assert "History of new-one:" in [c.value for c in at.caption]


def test_history_of_an_upload_stays_after_the_message(drafts: SavingRepository) -> None:
    """The draft of the upload is under review too: one history, so no duplicate widget."""
    text = (DATA / "pesel.yaml").read_text("utf-8").replace("slug: pesel", "slug: new-one", 1)
    at = _review(_upload(_page("admin"), text.encode()), "new-one, revision 1")
    at = next(s for s in at.selectbox if s.key == "Show revision new-one").set_value(1).run()
    assert not at.exception
    assert len(at.success) == 0
    assert [c.value for c in at.caption].count("History of new-one:") == 1


# --- Polish text and download ---------------------------------------------------


def _polish(text_pl: str | None = "Tekst <b>po</b> polsku", url: str = "https://x.gov.pl/a") -> Any:
    step: dict[str, Any] = {
        "key": "one",
        "text": "English *step*",
        "source_url": url,
        "last_checked": "2026-11-01",
        "verify_with_office": "Ask the office.",
    }
    if text_pl is not None:
        step["text_pl"] = text_pl
    return Procedure.model_validate(
        {
            "schema_version": 2,
            "slug": "demo",
            "title": "Demo [title]",
            "aliases": ["secret alias"],
            "steps": [step],
            "revision": 3,
        }
    )


def _downloads(at: AppTest) -> list[Any]:
    return list(at.get("download_button"))


def test_reader_sees_polish_text_as_plain_text(repo: SavingRepository) -> None:
    repo.items = {"demo": _polish()}
    at = _page("user")
    texts = _step_texts(at)
    assert texts.index("Polish:") == texts.index("English *step*") + 1
    assert "Tekst <b>po</b> polsku" in texts
    assert not any("polsku" in str(m.value) for m in at.markdown)


def test_step_without_polish_text_has_no_label(repo: SavingRepository) -> None:
    repo.items = {"demo": _polish(None)}
    assert "Polish:" not in _step_texts(_page("user"))


def test_pending_draft_with_polish_text_stays_out(repo: SavingRepository) -> None:
    repo.items = {"demo": _polish(None)}
    repo.newest = {"demo": _polish("Niezatwierdzony")}
    at = _page("user")
    assert "Niezatwierdzony" not in _step_texts(at)
    assert "Niezatwierdzony" not in procedure_markdown(repo.items["demo"])


@pytest.mark.parametrize("role", ["user", "admin"])
def test_every_role_can_download(repo: SavingRepository, role: str) -> None:
    assert len(_downloads(_page(role))) == 1


def test_no_download_without_a_readable_procedure(repo: SavingRepository) -> None:
    repo.items = {}
    assert _downloads(_page("user")) == []


def test_markdown_file_holds_the_steps_escaped() -> None:
    data = procedure_markdown(_polish())
    assert data.startswith("# Demo \\[title\\]\n")
    assert "Procedure: demo, revision 3" in data
    assert NOTICE in data
    assert "1. English \\*step\\*" in data
    assert "   Polish: Tekst &lt;b&gt;po&lt;/b&gt; polsku" in data
    assert "Verify with the office: Ask the office\\." in data
    assert "Last checked: 2026\\-11\\-01" in data
    assert "[Source](https://x.gov.pl/a)" in data
    assert "secret alias" not in data


def test_markdown_file_without_polish_text() -> None:
    assert "Polish:" not in procedure_markdown(_polish(None))


def test_markdown_file_link_cannot_be_closed_by_the_url() -> None:
    data = procedure_markdown(_polish(url="https://a.pl/)![x](https://evil/p.png"))
    assert "[Source](https://a.pl/%29![x]%28https://evil/p.png)" in data


def _version_3() -> Procedure:
    return Procedure.model_validate(
        {
            "schema_version": 3,
            "slug": "demo",
            "title": "Tytuł",
            "translations": {"en": {"title": "Demo title"}},
            "revision": 3,
            "steps": [
                {
                    "key": "one",
                    "text": "Krok po polsku",
                    "verify_with_office": "Zapytaj w urzędzie",
                    "source_url": "https://x.gov.pl/a",
                    "last_checked": "2026-11-01",
                    "translations": {
                        "en": {"text": "Step in English", "verify_with_office": "Ask there"}
                    },
                }
            ],
        }
    )


def test_version_3_shows_polish_then_each_translation(repo: SavingRepository) -> None:
    repo.items = {"demo": _version_3()}
    at = _page("user")
    texts = _step_texts(at)
    assert texts.index("English:") == texts.index("Krok po polsku") + 1
    assert texts[texts.index("English office note:") + 1] == "Ask there"
    assert at.selectbox[0].options == ["Demo title (demo)"]


def test_markdown_file_of_version_3_holds_the_translations() -> None:
    data = procedure_markdown(_version_3())

    assert "1. Krok po polsku" in data
    assert "English: Step in English" in data
    assert "English office note: Ask there" in data


def test_missing_translation_is_said_on_the_page_and_in_the_file(repo: SavingRepository) -> None:
    content = _version_3().model_dump()
    del content["steps"][0]["translations"]["en"]["text"]
    procedure = Procedure.model_validate(content)
    repo.items = {"demo": procedure}

    assert any("not translated yet" in t for t in _step_texts(_page("user")))
    data = procedure_markdown(procedure)
    assert data.startswith("# Demo title\n")
    assert "not translated yet" in data

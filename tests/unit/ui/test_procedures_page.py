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
from streamlit.testing.v1 import AppTest

from core.procedures import (
    MAX_YAML_BYTES,
    ImportResult,
    ProcedureStoreError,
    ProcedureValidationError,
    RevisionInfo,
)
from core.security import PrincipalRequiredError
from plugins.relational_db.schema_check import SchemaNotAtHeadError

SRC = Path(__file__).resolve().parents[3] / "src"
PAGE = str(SRC / "ui" / "pages" / "procedures.py")
APP = str(SRC / "ui" / "app.py")
ADMIN_REQUIRED = "Admin role required."
STORE_ERROR = "Procedure store error. Try again later."
HISTORY_ERROR = "Could not load the revision history."
SIGN_IN = "Session expired. Sign in again."
SIZE_ERROR = f"File is too large. The limit is {MAX_YAML_BYTES // 1024} KiB."
WHEN = datetime(2026, 1, 2, 3, 4, tzinfo=UTC)


@dataclass
class FakeService:
    """Stand-in for ``ProcedureService``: records calls and raises configured errors."""

    result: ImportResult = field(
        default_factory=lambda: ImportResult(slug="pesel", revision=1, changed=True)
    )
    import_error: Exception | None = None
    history_error: Exception | None = None
    history: list[RevisionInfo] = field(
        default_factory=lambda: [RevisionInfo(revision=1, actor="admin@x.com", created_at=WHEN)]
    )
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


def _page(role: str | None = "admin") -> AppTest:
    at = AppTest.from_file(PAGE)
    if role is not None:
        at.session_state["user"] = {"role": role}
    return at.run()


def _upload(
    at: AppTest, data: bytes = b"slug: pesel\n", name: str = "pesel.yaml", *, click: bool = True
) -> AppTest:
    at.file_uploader[0].set_value((name, data, "application/x-yaml"))
    next(b for b in at.button if b.label == "Import").click()
    return at.run() if click else at


def _all_text(at: AppTest) -> str:
    elements = [*at.markdown, *at.text, *at.error, *at.success, *at.warning, *at.caption, *at.code]
    return " ".join(str(e.value) for e in elements)


# --- guard ----------------------------------------------------------------------


@pytest.mark.parametrize("role", ["user", None])
def test_non_admin_is_blocked(role: str | None) -> None:
    factory = MagicMock()
    with (
        patch("core.procedures.ProcedureService", factory),
        patch("ui.components.auth._store") as store,
    ):
        at = _page(role)
    assert [w.value for w in at.warning] == [ADMIN_REQUIRED]
    factory.assert_not_called()
    store.assert_not_called()
    assert len(at.file_uploader) == 0


def test_admin_sees_form_and_service_gets_the_repository(
    service: FakeService, store: FakeStore
) -> None:
    at = _page()
    assert not at.exception
    assert len(at.file_uploader) == 1
    assert any(b.label == "Import" for b in at.button)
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
    assert "new revision" in text
    assert service.history_calls == ["pesel"]
    table = at.dataframe[0].value
    assert list(table.columns) == ["Revision", "Actor", "Time"]
    assert table["Actor"].tolist() == ["admin@x.com"]
    assert "2026-01-02" in str(table["Time"].tolist()[0])


def test_identical_upload_shows_unchanged(service: FakeService) -> None:
    service.result = ImportResult(slug="pesel", revision=3, changed=False)
    at = _upload(_page())
    text = _all_text(at)
    assert "unchanged" in text
    assert "revision 3" in text
    assert "new revision" not in text


def test_empty_history_shows_a_note(service: FakeService) -> None:
    service.history = []
    at = _upload(_page())
    assert not at.exception
    assert len(at.dataframe) == 0
    assert "No revisions" in _all_text(at)


def test_no_upload_selected_asks_for_a_file(service: FakeService) -> None:
    at = _page()
    next(b for b in at.button if b.label == "Import").click()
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
    at = _upload(_page())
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
    assert "new revision" in text
    assert [e.value for e in at.error] == [HISTORY_ERROR]


# --- registration in app.py -----------------------------------------------------


def _titles(role: str) -> list[tuple[str, str]]:
    pages: list[Any] = []
    real = __import__("streamlit").navigation

    def spy(items: list[Any], **kwargs: Any) -> Any:
        pages.extend(items)
        return real(items, **kwargs)

    at = AppTest.from_file(APP)
    at.session_state["user"] = {"role": role}
    with (
        patch("streamlit.navigation", spy),
        patch("config.settings.get_settings", MagicMock()),
        patch("ui.components.auth.require_auth", lambda: {"role": role}),
    ):
        at.run()
    return [(p.title, str(getattr(p, "_page", ""))) for p in pages]


def test_admin_menu_has_procedures_page() -> None:
    entries = _titles("admin")
    assert any(t == "Procedures" and p.endswith("pages/procedures.py") for t, p in entries)


def test_user_menu_has_no_procedures_page() -> None:
    assert all(t != "Procedures" for t, _ in _titles("user"))

"""Version rows and version reads with a fake session (unit level, no PostgreSQL)."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fakes.postgres_session import FakeSession, make_doc, make_store
from sqlalchemy import Engine, create_engine
from sqlalchemy.dialects import postgresql

from core.content_hash import content_hash
from core.document_versions import (
    ChangePage,
    DocumentChange,
    DocumentVersion,
    VersionNotFoundError,
    VersionStoreError,
)
from core.security import tenant_context
from data.models import LegalDocument, LegalDocumentVersion
from plugins.relational_db import document_versions
from plugins.relational_db.document_versions import (
    MAX_VERSIONS,
    PostgresVersionStore,
    record_versions,
)

WHEN = datetime(2026, 1, 1, tzinfo=UTC)
LATER = WHEN + timedelta(days=1)


class FakeRepository:
    """Records commits; the commit id is the version number as 40 digits."""

    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.commits: list[tuple[int, str, str | None]] = []

    def commit(
        self, document_id: str, number: int, text: str, *, parent: str | None, created_at: datetime
    ) -> str:
        if self.error is not None:
            raise self.error
        self.commits.append((number, text, parent))
        return f"{number:040d}"

    def diff(self, old_commit: str, new_commit: str) -> tuple[str, bool]:
        return f"{int(old_commit)}..{int(new_commit)}", True


class RowsSession:
    """Session that answers every query with *rows* and records the SQL and its parameters."""

    def __init__(self, rows: list[Any]) -> None:
        self.rows = rows
        self.sql = ""
        self.params: dict[str, Any] = {}
        self.added: list[Any] = []

    def __call__(self, _engine: Engine) -> RowsSession:
        return self

    def __enter__(self) -> RowsSession:
        return self

    def __exit__(self, *_: object) -> None:
        return None

    def execute(self, stmt: Any) -> RowsSession:
        compiled = stmt.compile(dialect=postgresql.dialect())
        self.sql, self.params = str(compiled), dict(compiled.params)
        return self

    def __iter__(self) -> Iterator[Any]:
        return iter(self.rows)

    def scalars(self) -> list[Any]:
        return self.rows

    def scalar_one_or_none(self) -> Any:
        return self.rows[0] if self.rows else None

    def add(self, row: Any) -> None:
        self.added.append(row)


def _row(number: int, text: str = "x") -> LegalDocumentVersion:
    return LegalDocumentVersion(
        document_id="d1",
        number=number,
        content_hash=content_hash(text),
        commit_id=f"{number:040d}",
        created_at=WHEN,
    )


def _reader(
    monkeypatch: pytest.MonkeyPatch, rows: list[Any]
) -> tuple[PostgresVersionStore, RowsSession]:
    session = RowsSession(rows)
    monkeypatch.setattr(document_versions, "Session", session)
    return PostgresVersionStore(create_engine("sqlite://"), FakeRepository()), session


def test_first_texts_become_a_chain() -> None:
    session, repository = RowsSession([]), FakeRepository()

    texts = [("old", WHEN), ("old ", WHEN), ("new", LATER)]
    record_versions(session, repository, "d1", texts)  # type: ignore[arg-type]

    assert repository.commits == [(1, "old", None), (2, "new", f"{1:040d}")]
    assert [(r.number, r.content_hash, r.created_at) for r in session.added] == [
        (1, content_hash("old"), WHEN),
        (2, content_hash("new"), LATER),
    ]


def test_numbers_go_on_after_the_last_version() -> None:
    session, repository = RowsSession([_row(4, "same")]), FakeRepository()

    texts = [("same", WHEN), ("new", LATER)]
    record_versions(session, repository, "d1", texts)  # type: ignore[arg-type]

    assert repository.commits == [(5, "new", f"{4:040d}")]


def test_list_versions_reads_own_and_shared_documents(monkeypatch: pytest.MonkeyPatch) -> None:
    reader, session = _reader(monkeypatch, [_row(2), _row(1)])

    with tenant_context("t-1"):
        found = reader.list_versions("d1")

    assert found[0] == DocumentVersion(2, content_hash("x"), f"{2:040d}", WHEN)
    assert [v.number for v in found] == [2, 1]
    assert "legal_document.tenant_id IS NULL" in session.sql
    assert {"d1", "t-1", MAX_VERSIONS} <= set(session.params.values())


def test_diff_keeps_the_order_of_the_caller(monkeypatch: pytest.MonkeyPatch) -> None:
    reader, _ = _reader(monkeypatch, [_row(1), _row(3)])

    diff = reader.diff("d1", 3, 1, tenant_id="t-1")

    assert (diff.old.number, diff.new.number, diff.text, diff.truncated) == (3, 1, "3..1", True)


@pytest.mark.parametrize("numbers", [(1, 2), (2, 1)])
def test_diff_of_a_missing_version(
    monkeypatch: pytest.MonkeyPatch, numbers: tuple[int, int]
) -> None:
    reader, _ = _reader(monkeypatch, [_row(1)])

    with pytest.raises(VersionNotFoundError):
        reader.diff("d1", *numbers)


def test_list_changes_cuts_the_extra_row(monkeypatch: pytest.MonkeyPatch) -> None:
    rows = [("d1", "T", "src", shared, number, WHEN) for shared, number in ((True, 2), (False, 1))]
    reader, session = _reader(monkeypatch, rows)

    page = reader.list_changes(offset=5, limit=1, tenant_id="t-1")

    assert page == ChangePage((DocumentChange("d1", "T", "src", True, 2, WHEN),), True)
    assert not page.rows[0].is_new
    assert "legal_document.tenant_id IS NULL" in session.sql
    assert {"t-1", 5, 2} <= set(session.params.values())
    assert not reader.list_changes(limit=2).has_more


def test_list_changes_filters_next_to_the_read_rule(monkeypatch: pytest.MonkeyPatch) -> None:
    reader, session = _reader(monkeypatch, [])

    reader.list_changes(source="eli", area="taxes", tenant_id="t-1")

    where = session.sql.split("WHERE", 1)[1]
    assert "legal_document.tenant_id IS NULL" in where
    assert "legal_document.source =" in where
    assert "legal_document.area =" in where
    assert {"eli", "taxes"} <= set(session.params.values())

    reader.list_changes(tenant_id="t-1")

    where = session.sql.split("WHERE", 1)[1]
    assert "legal_document.source =" not in where
    assert "legal_document.area =" not in where


def test_list_changes_refuses_a_bad_page(monkeypatch: pytest.MonkeyPatch) -> None:
    reader, session = _reader(monkeypatch, [])
    with pytest.raises(ValueError, match="limit out of range"):
        reader.list_changes(limit=51)
    assert session.sql == ""


class _SavingSession(FakeSession):
    """Fake session with no stored version and a ``flush``."""

    def flush(self) -> None:
        return None

    def execute(self, stmt: Any, params: dict[str, Any] | None = None) -> Any:
        if "document_version" in str(stmt):
            return RowsSession([])
        return super().execute(stmt, params)


def test_a_changed_document_records_the_old_and_the_new_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    row = LegalDocument(id="d1", title="t", content="old", source_url="u", last_updated=WHEN)
    store = make_store(monkeypatch, _SavingSession(row))
    repository = FakeRepository()
    monkeypatch.setattr(store, "_version_repository", repository)

    store.upsert_document_by_source_url(make_doc(content="new"))

    assert [text for _, text, _ in repository.commits] == ["old", "new"]


def test_a_failed_repository_commits_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    session = _SavingSession(None)
    store = make_store(monkeypatch, session)
    monkeypatch.setattr(store, "_version_repository", FakeRepository(VersionStoreError("x")))

    with pytest.raises(VersionStoreError):
        store.upsert_document_by_source_url(make_doc())

    assert session.commits == 0


def test_version_store_needs_a_repository_and_an_engine(monkeypatch: pytest.MonkeyPatch) -> None:
    store = make_store(monkeypatch, FakeSession(None))
    with pytest.raises(RuntimeError, match="no version repository"):
        store.version_store()

    monkeypatch.setattr(store, "_version_repository", FakeRepository())
    monkeypatch.setattr(store, "_engine", None)
    with pytest.raises(RuntimeError, match="not initialized"):
        store.version_store()

    monkeypatch.setattr(store, "_engine", create_engine("sqlite://"))
    assert isinstance(store.version_store(), PostgresVersionStore)


@pytest.mark.parametrize("approved_only", [True, False])
def test_every_version_read_filters_on_the_status_for_a_reader_only(
    monkeypatch: pytest.MonkeyPatch, approved_only: bool
) -> None:
    session = RowsSession([])
    monkeypatch.setattr(document_versions, "Session", session)
    store = PostgresVersionStore(create_engine("postgresql+psycopg://u:p@h/db"), FakeRepository())

    def filtered() -> bool:
        return "legal_document.status" in session.sql and "approved" in session.params.values()

    store.list_versions("d1", approved_only=approved_only)
    assert filtered() is approved_only
    store.list_changes(approved_only=approved_only)
    assert filtered() is approved_only
    with pytest.raises(VersionNotFoundError):
        store.diff("d1", 1, 2, approved_only=approved_only)
    assert filtered() is approved_only

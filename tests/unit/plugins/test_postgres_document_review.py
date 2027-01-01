"""Store list methods for the Documents page (compiled SQL, no database)."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import SQLAlchemyError

from core.security.principal import (
    PrincipalRequiredError,
    RequestPrincipal,
    principal_context,
)
from plugins.relational_db import postgres as pg
from plugins.relational_db.postgres import (
    PostgreSQLStore,
    StoreDocumentNotFoundError,
    StoreQueryTimedOutError,
)
from plugins.relational_db.sources import list_sources_stmt


def _sql(stmt: Any) -> str:
    return str(stmt.compile(dialect=postgresql.dialect()))


def _params(stmt: Any) -> dict[str, Any]:
    return stmt.compile(dialect=postgresql.dialect()).params


def test_list_bad_argument_does_not_initialize(monkeypatch: pytest.MonkeyPatch) -> None:
    store = PostgreSQLStore()
    calls: list[int] = []
    monkeypatch.setattr(store, "initialize", lambda: calls.append(1))
    with pytest.raises(ValueError, match="limit"):
        store.list_documents(limit=0)
    with pytest.raises(ValueError, match="status"):
        store.list_documents(status="bogus")
    assert calls == []


def test_list_rows_stmt_selects_summary_columns_without_content() -> None:
    preds = pg._list_predicates("", None, None, None)
    sql = _sql(pg._list_rows_stmt(preds, 0, 20))
    select_list = sql.split("FROM")[0]
    for col in ("id", "title", "source", "status", "last_updated", "tenant_id"):
        assert f"legal_document.{col}" in select_list
    assert "content" not in select_list
    assert "ORDER BY legal_document.last_updated DESC, legal_document.id DESC" in sql


def test_list_search_predicate_escapes_wildcards() -> None:
    preds = pg._list_predicates("50%_/x", None, None, None)
    stmt = pg._list_rows_stmt(preds, 0, 20)
    sql = _sql(stmt)
    assert "ILIKE" in sql or "lower(" in sql
    assert "ESCAPE '/'" in sql
    values = [v for v in _params(stmt).values() if isinstance(v, str) and "x" in v]
    assert any("/%" in v and "/_" in v and "//" in v for v in values)


@pytest.mark.parametrize("query", ["", "   "])
def test_list_blank_query_adds_no_search_predicate(query: str) -> None:
    preds = pg._list_predicates(query, None, None, None)
    assert "ESCAPE" not in _sql(pg._list_rows_stmt(preds, 0, 20))
    assert "ESCAPE" not in _sql(pg._list_count_stmt(preds))


def test_list_sources_stmt_jumps_by_index_and_is_capped() -> None:
    sql = _sql(list_sources_stmt(None))
    assert sql.startswith("WITH RECURSIVE")
    assert "ORDER BY legal_document.tenant_id, legal_document.source" in sql
    assert "least(" not in sql
    assert 100 in _params(list_sources_stmt(None)).values()


def test_list_sources_stmt_reads_shared_and_own_rows() -> None:
    stmt = list_sources_stmt("t1")
    assert "least(" in _sql(stmt)
    assert _sql(stmt).count("legal_document.tenant_id IS NULL") == 2
    assert list(_params(stmt).values()).count("t1") == 2


class _FakeSession:
    """Dispatches by statement shape: rows-plus-count, count-only, or ``SET LOCAL``.

    The merged rows statement always selects the row columns (e.g.
    ``legal_document.id``) alongside its ``count(*) OVER()`` column, so dispatch
    matches on a column only the rows statement has, not on ``"count(" in sql``
    alone (true for both the merged statement and the count-only fallback).
    """

    def __init__(self, rows: list[Any], count: int = 7) -> None:
        self._rows = rows
        self._count = count
        self.statements: list[str] = []

    def __enter__(self) -> _FakeSession:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def begin(self) -> _FakeSession:
        return self

    def execute(self, stmt: Any, params: Any = None) -> Any:
        sql = _sql(stmt)
        self.statements.append(sql)
        if "legal_document.id" in sql:
            return SimpleNamespace(all=lambda: self._rows)
        if "count(" in sql:
            return SimpleNamespace(scalar_one=lambda: self._count)
        return SimpleNamespace()


def test_list_documents_sets_shared_and_hides_tenant(monkeypatch: pytest.MonkeyPatch) -> None:
    now = datetime(2026, 1, 1, tzinfo=UTC)

    def row(i: int, tenant: str | None, total: int = 7) -> Any:
        return SimpleNamespace(
            id=i,
            title="t",
            source="s",
            status="active",
            last_updated=now,
            tenant_id=tenant,
            total=total,
        )

    store = PostgreSQLStore()
    monkeypatch.setattr(store, "_ensure_initialized", lambda: None)
    fake = _FakeSession([row(1, None), row(2, "acme")])
    monkeypatch.setattr(pg, "Session", lambda _engine: fake)
    page = store.list_documents()
    assert [r.shared for r in page.rows] == [True, False]
    assert page.total == 7
    assert not any(hasattr(r, "tenant_id") for r in page.rows)


# --- T1 (#333): merged query, count-only fallback, statement timeout ----------------


def test_list_documents_merged_query_matches_two_query_shape_for_valid_offset(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One scan (SET LOCAL + merged rows-plus-count) supplies the same rows/total."""
    now = datetime(2026, 1, 1, tzinfo=UTC)

    def row(i: int, tenant: str | None) -> Any:
        return SimpleNamespace(
            id=i,
            title=f"t{i}",
            source="s",
            status="active",
            last_updated=now,
            tenant_id=tenant,
            total=42,
        )

    store = PostgreSQLStore()
    monkeypatch.setattr(store, "_ensure_initialized", lambda: None)
    fake = _FakeSession([row(1, None), row(2, "acme")], count=999)
    monkeypatch.setattr(pg, "Session", lambda _engine: fake)
    page = store.list_documents()
    assert [r.id for r in page.rows] == [1, 2]
    assert page.total == 42
    # No fallback count-only query runs when the merged statement already has rows.
    assert sum("legal_document.id" in s for s in fake.statements) == 1
    assert sum(s.startswith("SELECT count(*) AS") for s in fake.statements) == 0


def test_list_documents_count_only_fallback_when_offset_past_result_set(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Zero rows (offset past the end) triggers the count(*)-only fallback for the total."""
    store = PostgreSQLStore()
    monkeypatch.setattr(store, "_ensure_initialized", lambda: None)
    fake = _FakeSession([], count=3)
    monkeypatch.setattr(pg, "Session", lambda _engine: fake)
    page = store.list_documents(offset=1000)
    assert page.rows == ()
    assert page.total == 3
    assert sum(s.startswith("SELECT count(*) AS") for s in fake.statements) == 1


class _CancelingSession:
    """Fake session whose execute raises a SQLAlchemyError with SQLSTATE 57014."""

    def __enter__(self) -> _CancelingSession:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def begin(self) -> _CancelingSession:
        return self

    def execute(self, stmt: Any, params: Any = None) -> Any:
        sql = _sql(stmt)
        if "legal_document.id" in sql:
            raise _make_cancel_error(SimpleNamespace(sqlstate="57014"))
        return SimpleNamespace()


def _make_cancel_error(orig: SimpleNamespace) -> SQLAlchemyError:
    error = SQLAlchemyError("canceling statement due to statement timeout")
    error.orig = orig  # type: ignore[attr-defined]
    return error


def test_list_documents_raises_timed_out_on_sqlstate_57014(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = PostgreSQLStore()
    monkeypatch.setattr(store, "_ensure_initialized", lambda: None)
    fake = _CancelingSession()
    monkeypatch.setattr(pg, "Session", lambda _engine: fake)
    with pytest.raises(StoreQueryTimedOutError):
        store.list_documents()


def test_store_query_timed_out_error_is_exported() -> None:
    assert "StoreQueryTimedOutError" in pg.__all__


_LOGGER = "plugins.relational_db.postgres"
_ADMIN_EMAIL = "boss@example.com"


@pytest.mark.parametrize(
    "principal",
    [
        None,
        RequestPrincipal(email=_ADMIN_EMAIL, role="user"),
        RequestPrincipal(email="   ", role="admin"),
    ],
)
def test_approve_requires_admin_principal_before_initialize(
    monkeypatch: pytest.MonkeyPatch, principal: RequestPrincipal | None
) -> None:
    store = PostgreSQLStore()
    calls: list[int] = []
    monkeypatch.setattr(store, "initialize", lambda: calls.append(1))
    with principal_context(principal), pytest.raises(PrincipalRequiredError, match="principal"):
        store.approve("doc-1", expected_hash="h")
    assert calls == []


class _ApproveSession:
    """Fake session: ``approve_document`` returns *outcome*; records the bound values."""

    def __init__(self, outcome: str) -> None:
        self._outcome = outcome
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def __enter__(self) -> _ApproveSession:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def begin(self) -> _ApproveSession:
        return self

    def execute(self, stmt: Any, params: dict[str, Any]) -> Any:
        self.calls.append((str(stmt), params))
        return SimpleNamespace(scalar_one=lambda: self._outcome)


def _approve(
    monkeypatch: pytest.MonkeyPatch, outcome: str, area: str | None = None
) -> _ApproveSession:
    store = PostgreSQLStore()
    monkeypatch.setattr(store, "_ensure_initialized", lambda: None)
    fake = _ApproveSession(outcome)
    monkeypatch.setattr(pg, "Session", lambda _engine: fake)
    with principal_context(RequestPrincipal(email=f" {_ADMIN_EMAIL} ", role="admin")):
        store.approve("doc-1", area, expected_hash="h")
    return fake


def test_approve_logs_document_id_without_admin_email(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level("INFO", logger=_LOGGER):
        _approve(monkeypatch, "approved")
    records = [r for r in caplog.records if r.name == _LOGGER]
    assert len(records) == 1
    assert "doc-1" in records[0].getMessage()
    assert _ADMIN_EMAIL not in records[0].getMessage()


def test_approve_already_approved_is_silent_noop(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level("INFO", logger=_LOGGER):
        fake = _approve(monkeypatch, "unchanged")
    assert len(fake.calls) == 1
    assert [r for r in caplog.records if r.name == _LOGGER] == []


def test_approve_missing_document_raises_not_found_without_log(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    with (
        caplog.at_level("INFO", logger=_LOGGER),
        pytest.raises(StoreDocumentNotFoundError, match="Document not found: doc-1"),
    ):
        _approve(monkeypatch, "missing")
    assert [r for r in caplog.records if r.name == _LOGGER] == []


def test_approve_changed_text_raises_and_calls_no_listener(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    notified: list[str] = []
    monkeypatch.setattr(PostgreSQLStore, "_notify", lambda *args: notified.append(args[-1]))
    with (
        caplog.at_level("INFO", logger=_LOGGER),
        pytest.raises(pg.StoreDocumentTextChangedError, match="Document text changed: doc-1"),
    ):
        _approve(monkeypatch, "changed")
    assert notified == []
    assert [r for r in caplog.records if r.name == _LOGGER] == []


def test_approve_bad_area_does_not_initialize(monkeypatch: pytest.MonkeyPatch) -> None:
    store = PostgreSQLStore()
    calls: list[int] = []
    monkeypatch.setattr(store, "initialize", lambda: calls.append(1))
    with (
        principal_context(RequestPrincipal(email=_ADMIN_EMAIL, role="admin")),
        pytest.raises(ValueError, match="area is invalid"),
    ):
        store.approve("doc-1", "tax", expected_hash="h")
    assert calls == []


@pytest.mark.parametrize("area", [None, "taxes"])
def test_approve_sends_the_area_and_the_principal_email(
    monkeypatch: pytest.MonkeyPatch, area: str | None
) -> None:
    [(sql, params)] = _approve(monkeypatch, "approved", area).calls
    assert "public.approve_document(" in sql
    assert params == {"id": "doc-1", "area": area, "actor": _ADMIN_EMAIL, "hash": "h"}


@pytest.mark.parametrize("tenant", [None, "t1"])
def test_list_sources_stmt_for_a_reader_counts_approved_rows_only(tenant: str | None) -> None:
    reader = list_sources_stmt(tenant, approved_only=True)
    assert "legal_document.status" in _sql(reader)
    assert "approved" in _params(reader).values()
    assert "legal_document.status" not in _sql(list_sources_stmt(tenant))

"""Store list methods for the Documents page (compiled SQL, no database)."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy.dialects import postgresql

from plugins.relational_db import postgres as pg
from plugins.relational_db.postgres import PostgreSQLStore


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


def test_list_sources_stmt_is_distinct_sorted_and_capped() -> None:
    stmt = pg._list_sources_stmt(None)
    sql = _sql(stmt)
    assert "DISTINCT" in sql
    assert "ORDER BY legal_document.source" in sql
    assert 100 in _params(stmt).values()


class _FakeSession:
    def __init__(self, rows: list[Any]) -> None:
        self._rows = rows

    def __enter__(self) -> _FakeSession:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def execute(self, stmt: Any) -> Any:
        if "count(" in _sql(stmt):
            return SimpleNamespace(scalar_one=lambda: 7)
        return SimpleNamespace(all=lambda: self._rows)


def test_list_documents_sets_shared_and_hides_tenant(monkeypatch: pytest.MonkeyPatch) -> None:
    now = datetime(2026, 1, 1, tzinfo=UTC)

    def row(i: int, tenant: str | None) -> Any:
        return SimpleNamespace(
            id=i, title="t", source="s", status="active", last_updated=now, tenant_id=tenant
        )

    store = PostgreSQLStore()
    monkeypatch.setattr(store, "_ensure_initialized", lambda: None)
    fake = _FakeSession([row(1, None), row(2, "acme")])
    monkeypatch.setattr(pg, "Session", lambda _engine: fake)
    page = store.list_documents()
    assert [r.shared for r in page.rows] == [True, False]
    assert page.total == 7
    assert not any(hasattr(r, "tenant_id") for r in page.rows)

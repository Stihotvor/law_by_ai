"""Facet columns on writes, filter predicates and ``facet_counts`` (no database)."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pytest
from fakes.postgres_session import FakeSession, make_doc, make_store, store_warnings
from sqlalchemy import select
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import SQLAlchemyError

from core.documents import MAX_FACET_COUNTS, DocumentFilters, FacetCount
from data.models import LegalDocument
from plugins.relational_db import postgres
from plugins.relational_db.facets import facet_counts_stmt, filter_predicates
from plugins.relational_db.mappers import apply_update
from plugins.relational_db.postgres import PostgreSQLStore, StoreQueryTimedOutError


def _compiled(stmt: Any) -> Any:
    return stmt.compile(dialect=postgresql.dialect())


def test_new_document_keeps_type_and_jurisdiction_but_drops_area(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    session = FakeSession(None)
    make_store(monkeypatch, session).save_document(
        make_doc(doc_type=" Ustawa ", jurisdiction="PL", area="taxes")
    )
    row = session.added[0]
    assert (row.doc_type, row.jurisdiction, row.area) == ("Ustawa", "PL", None)
    assert store_warnings(caplog) == ["save_document ignored keys: ['area']"]


@pytest.mark.parametrize("value", [None, "", "  "])
def test_blank_type_is_stored_as_null(monkeypatch: pytest.MonkeyPatch, value: str | None) -> None:
    session = FakeSession(None)
    make_store(monkeypatch, session).save_document(make_doc(doc_type=value))
    assert session.added[0].doc_type is None


def test_update_changes_type_and_jurisdiction_only() -> None:
    row = LegalDocument(doc_type="Ustawa", jurisdiction="PL", area="family")
    dropped = apply_update(row, {"doc_type": "", "jurisdiction": "EU ", "area": "taxes"})
    assert (row.doc_type, row.jurisdiction, row.area) == (None, "EU", "family")
    assert dropped == ["area"]


def test_no_filters_give_no_predicates() -> None:
    assert filter_predicates(None) == []
    assert filter_predicates(DocumentFilters()) == []


def test_every_filter_is_one_and_predicate() -> None:
    start, end = datetime(2026, 1, 1, tzinfo=UTC), datetime(2026, 2, 1, tzinfo=UTC)
    preds = filter_predicates(
        DocumentFilters(
            area="taxes",
            jurisdiction="PL",
            doc_type="Ustawa",
            status="approved",
            updated_from=start,
            updated_before=end,
        )
    )
    compiled = _compiled(select(LegalDocument.id).where(*preds))
    where = str(compiled).split("WHERE")[1]
    assert where.count(" AND ") == 5
    assert "last_updated >= " in where
    assert "last_updated < " in where
    assert set(compiled.params.values()) == {"taxes", "PL", "Ustawa", "approved", start, end}


def test_facet_statement_scans_once_and_is_capped() -> None:
    compiled = _compiled(facet_counts_stmt([]))
    assert str(compiled).count("FROM legal_document") == 1
    assert "GROUPING SETS" in str(compiled)
    assert MAX_FACET_COUNTS in compiled.params.values()


class _Session:
    """Fake session: records SQL; the facet statement returns *rows* or raises *error*."""

    def __init__(self, rows: list[Any], error: Exception | None = None) -> None:
        self.rows, self.error = rows, error
        self.statements: list[str] = []

    def __enter__(self) -> _Session:
        return self

    def __exit__(self, *_: object) -> None:
        return None

    def begin(self) -> _Session:
        return self

    def execute(self, stmt: Any, params: Any = None) -> Any:
        sql = str(_compiled(stmt))
        self.statements.append(sql)
        if "GROUPING SETS" in sql and self.error is not None:
            raise self.error
        return SimpleNamespace(all=lambda: self.rows)


def _store(monkeypatch: pytest.MonkeyPatch, session: _Session) -> PostgreSQLStore:
    store = PostgreSQLStore()
    monkeypatch.setattr(store, "_ensure_initialized", lambda: None)
    monkeypatch.setattr(postgres, "Session", lambda _engine: session)
    return store


def test_facet_counts_maps_rows_under_a_statement_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    session = _Session([SimpleNamespace(field="area", value="taxes", documents=4)])
    assert _store(monkeypatch, session).facet_counts() == [FacetCount("area", "taxes", 4)]
    assert "statement_timeout" in session.statements[0]
    assert "search_document_ids" not in session.statements[1]


def test_facet_counts_uses_the_search_match(monkeypatch: pytest.MonkeyPatch) -> None:
    session = _Session([])
    assert _store(monkeypatch, session).facet_counts("dzieci") == []
    assert "search_document_ids" in session.statements[1]


def test_query_without_words_counts_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    session = _Session([SimpleNamespace(field="area", value="taxes", documents=4)])
    assert _store(monkeypatch, session).facet_counts(" ?! ") == []
    assert session.statements == []


@pytest.mark.parametrize(
    ("sqlstate", "expected"), [("57014", StoreQueryTimedOutError), ("42P01", SQLAlchemyError)]
)
def test_facet_counts_maps_only_the_timeout(
    monkeypatch: pytest.MonkeyPatch, sqlstate: str, expected: type[Exception]
) -> None:
    error = SQLAlchemyError("database error")
    error.orig = SimpleNamespace(sqlstate=sqlstate)  # type: ignore[attr-defined]
    with pytest.raises(expected):
        _store(monkeypatch, _Session([], error)).facet_counts()

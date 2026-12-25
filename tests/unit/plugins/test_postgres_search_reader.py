"""``PostgresSearchReader`` at unit level: tenant rule, fallbacks and errors (no PostgreSQL)."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import OperationalError

from core.documents import DocumentFilters
from core.search.errors import SearchSourceError
from core.security import tenant_context
from plugins.relational_db import search_reader
from plugins.relational_db.postgres import PostgreSQLStore
from plugins.relational_db.search_reader import PostgresSearchReader

APPROVED = DocumentFilters(status="approved")
SHARED_ONLY = "legal_document.tenant_id IS NULL"


@pytest.fixture
def session(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    fake = MagicMock()
    fake.__enter__.return_value = fake
    monkeypatch.setattr(search_reader, "Session", lambda _engine: fake)
    monkeypatch.setattr(search_reader, "_set_statement_timeout", lambda *_: None)
    return fake


def _reader() -> PostgresSearchReader:
    return PostgresSearchReader(MagicMock(), 300)


def _sql(session: MagicMock) -> list[str]:
    calls = session.execute.call_args_list
    return [str(c.args[0].compile(dialect=postgresql.dialect())) for c in calls]


def _pairs(*results: list[tuple[str, str]]) -> list[Any]:
    return [SimpleNamespace(tuples=lambda r=r: SimpleNamespace(all=lambda: r)) for r in results]


def test_text_ranking_reads_ids_only(session: MagicMock) -> None:
    session.execute.return_value.scalars.return_value = iter(["b", "a"])
    assert _reader().text_ranking("wniosek", APPROVED, 5) == ["b", "a"]
    (sql,) = _sql(session)
    assert sql.startswith("SELECT legal_document.id \nFROM")
    assert SHARED_ONLY in sql
    assert "legal_document.status =" in sql


def test_text_ranking_without_words_reads_nothing(session: MagicMock) -> None:
    assert _reader().text_ranking("?!", APPROVED, 5) == []
    session.execute.assert_not_called()


def test_documents_keep_the_tenant_rule_and_the_filters(session: MagicMock) -> None:
    row = SimpleNamespace(
        id="a",
        title="T",
        source="s",
        source_url="https://example.org",
        last_updated=datetime(2026, 1, 1, tzinfo=UTC),
        area="family",
        jurisdiction=None,
        doc_type="Ustawa",
    )
    session.execute.return_value = [row]
    with tenant_context("t-1"):
        found = _reader().documents(["a", "b"], APPROVED)
    assert (found["a"].title, found["a"].area, found["a"].doc_type) == ("T", "family", "Ustawa")
    assert list(found) == ["a"]
    (sql,) = _sql(session)
    assert "legal_document.tenant_id = " in sql
    assert "legal_document.content" not in sql


def test_quotes_fall_back_from_position_to_words_to_the_text_start(session: MagicMock) -> None:
    session.execute.side_effect = _pairs([("a", "at 3")], [("b", "best")], [("d", "start")])
    quotes = _reader().quotes({"a": 3, "b": None, "c": 9, "d": None}, "wniosek")
    assert quotes == {"a": "at 3", "b": "best", "d": "start"}
    statements = _sql(session)
    assert len(statements) == 3
    assert all(SHARED_ONLY in sql for sql in statements)
    assert "DISTINCT ON (chunk.document_id)" in statements[1]


def test_quotes_stop_when_every_document_has_one(session: MagicMock) -> None:
    session.execute.side_effect = _pairs([("a", "at 3")])
    assert _reader().quotes({"a": 3}, "wniosek") == {"a": "at 3"}


def test_quotes_without_words_skip_the_ranking(session: MagicMock) -> None:
    session.execute.side_effect = _pairs([("a", "start")])
    assert _reader().quotes({"a": None}, "?!") == {"a": "start"}


def test_a_database_error_has_the_sqlstate_only(
    session: MagicMock, caplog: pytest.LogCaptureFixture
) -> None:
    orig = Exception("secret value")
    orig.sqlstate = "57014"  # type: ignore[attr-defined]
    session.execute.side_effect = OperationalError("SELECT secret", {}, orig)
    with pytest.raises(SearchSourceError, match="documents failed: sqlstate=57014") as info:
        _reader().documents(["a"], APPROVED)
    assert info.value.__cause__ is None
    assert "secret" not in caplog.text


def test_store_accessor(monkeypatch: pytest.MonkeyPatch) -> None:
    store = PostgreSQLStore()
    monkeypatch.setattr(store, "_ensure_initialized", lambda: None)
    with pytest.raises(RuntimeError, match="not initialized"):
        store.search_reader()
    store._engine = MagicMock()
    assert isinstance(store.search_reader(), PostgresSearchReader)

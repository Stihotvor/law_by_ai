"""When the document writes of ``PostgreSQLStore`` recompute ``search_vector`` (issue #85)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from fakes.postgres_session import FakeSession, make_doc, make_store
from sqlalchemy.dialects import postgresql

from data.models import LegalDocument
from plugins.relational_db.postgres import PostgreSQLStore

_Write = Callable[[PostgreSQLStore, dict[str, Any]], object]


def _save(store: PostgreSQLStore, payload: dict[str, Any]) -> object:
    return store.save_document({"id": "d1", **payload}, tenant_id="A")


def _update(store: PostgreSQLStore, payload: dict[str, Any]) -> object:
    return store.update_document("d1", payload, tenant_id="A")


_WRITES = pytest.mark.parametrize("write", [_save, _update], ids=["save", "update"])


def _row() -> LegalDocument:
    return LegalDocument(
        id="d1", title="oldtitle", content="keptcontent", source_url="u", tenant_id="A"
    )


def _terms(row: LegalDocument) -> set[str]:
    compiled = row.search_vector.compile(dialect=postgresql.dialect())
    return set(compiled.params.values())


@_WRITES
def test_payload_without_text_keeps_the_vector(
    monkeypatch: pytest.MonkeyPatch, write: _Write
) -> None:
    row = _row()
    write(make_store(monkeypatch, FakeSession(row)), {"metadata": {"k": 1}})
    assert row.search_vector is None


@_WRITES
def test_title_only_payload_keeps_content_terms(
    monkeypatch: pytest.MonkeyPatch, write: _Write
) -> None:
    row = _row()
    write(make_store(monkeypatch, FakeSession(row)), {"title": "newtitle"})
    assert _terms(row) == {"newtitle", "keptcontent"}


@_WRITES
def test_content_only_payload_keeps_title_terms(
    monkeypatch: pytest.MonkeyPatch, write: _Write
) -> None:
    row = _row()
    write(make_store(monkeypatch, FakeSession(row)), {"content": "newcontent"})
    assert _terms(row) == {"oldtitle", "newcontent"}


def test_new_row_gets_a_vector(monkeypatch: pytest.MonkeyPatch) -> None:
    session = FakeSession(None)
    make_store(monkeypatch, session).save_document(make_doc(title="newtitle", content="newcontent"))
    assert _terms(session.added[0]) == {"newtitle", "newcontent"}

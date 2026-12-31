"""Retry and error mapping of a save by source URL, with a fake session (unit level)."""

from __future__ import annotations

from collections.abc import Callable
from types import SimpleNamespace
from typing import Any, cast

import pytest
from fakes.postgres_session import FakeResult, FakeSession, make_doc, make_store
from sqlalchemy import String
from sqlalchemy.exc import IntegrityError

from core.documents import SavedDocument, SaveOutcome
from data.models import LegalDocument
from plugins.relational_db.postgres import (
    MAX_SOURCE_URL_CHARS,
    SOURCE_URL_INDEX,
    UPSERT_ATTEMPTS,
    PostgreSQLStore,
    StoreDocumentDuplicateError,
    StoreDocumentSourceError,
)

URL = "https://example.org/Secret/?utm_source=x"


def _integrity_error(constraint: str) -> IntegrityError:
    orig = Exception(f"duplicate key ({URL})")
    orig.diag = SimpleNamespace(constraint_name=constraint)  # type: ignore[attr-defined]
    return IntegrityError("INSERT", {}, orig)


class _LosingSession(FakeSession):
    """The first *losses* commits fail on the unique index."""

    def __init__(self, losses: int) -> None:
        super().__init__(None)
        self.losses = losses

    def commit(self) -> None:
        self.losses -= 1
        if self.losses >= 0:
            raise _integrity_error(SOURCE_URL_INDEX)
        super().commit()


@pytest.mark.parametrize("losses", [0, 1, UPSERT_ATTEMPTS - 1])
def test_a_lost_insert_race_is_tried_again(monkeypatch: pytest.MonkeyPatch, losses: int) -> None:
    session = _LosingSession(losses)

    saved = make_store(monkeypatch, session).upsert_document_by_source_url(make_doc(source_url=URL))

    assert saved.outcome is SaveOutcome.NEW
    assert (session.commits, session.rollbacks) == (1, losses)


def test_tries_are_limited_and_the_error_hides_the_url(monkeypatch: pytest.MonkeyPatch) -> None:
    session = _LosingSession(UPSERT_ATTEMPTS)
    store = make_store(monkeypatch, session)

    with pytest.raises(StoreDocumentDuplicateError) as caught:
        store.upsert_document_by_source_url(make_doc(source_url=URL))

    assert session.rollbacks == UPSERT_ATTEMPTS
    assert "example.org" not in str(caught.value)


def test_a_known_url_updates_the_row(monkeypatch: pytest.MonkeyPatch) -> None:
    row = LegalDocument(id="d1", title="t", content="old", source_url=URL, status="approved")
    row.is_processed = True
    session = FakeSession(row)

    saved = make_store(monkeypatch, session).upsert_document_by_source_url(
        make_doc(source_url=URL, title="t2", content="changed")
    )

    assert saved == SavedDocument("d1", SaveOutcome.UPDATED)
    assert (row.title, row.content, row.status) == ("t2", "changed", "needs_review")
    assert row.is_processed is False  # new text must be indexed again
    assert session.added == []
    assert "FOR UPDATE" in session.statements[1]


def test_the_same_text_is_found_before_any_lock(monkeypatch: pytest.MonkeyPatch) -> None:
    session = FakeSession(None)
    monkeypatch.setattr(FakeResult, "scalar_one_or_none", lambda _self: "d1")

    saved = make_store(monkeypatch, session).upsert_document_by_source_url(make_doc(source_url=URL))

    assert saved == SavedDocument("d1", SaveOutcome.UNCHANGED)
    assert len(session.statements) == 1
    assert "FOR UPDATE" not in session.statements[0]


def test_the_same_text_saved_in_a_race_writes_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    """The check without a lock misses; the locked row then has the text already."""
    session = FakeSession(LegalDocument(id="d1", title="t", content="c", source_url=URL))

    saved = make_store(monkeypatch, session).upsert_document_by_source_url(make_doc(source_url=URL))

    assert saved == SavedDocument("d1", SaveOutcome.UNCHANGED)
    assert session.commits == 0


def test_an_empty_url_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    session = FakeSession(None)

    with pytest.raises(ValueError, match="source_url"):
        make_store(monkeypatch, session).upsert_document_by_source_url(make_doc(source_url=" "))

    assert session.statements == []


@pytest.mark.parametrize(
    "write",
    [
        PostgreSQLStore.save_document,
        PostgreSQLStore.upsert_document_by_source_url,
        lambda store, document: store.update_document("d1", document),
    ],
    ids=["save", "upsert", "update"],
)
def test_a_too_long_url_is_refused_before_the_database(
    monkeypatch: pytest.MonkeyPatch, write: Callable[[PostgreSQLStore, dict[str, Any]], object]
) -> None:
    session = FakeSession(None)
    url = URL.ljust(MAX_SOURCE_URL_CHARS + 1, "x")

    with pytest.raises(ValueError, match="longer than 1024 characters") as caught:
        write(make_store(monkeypatch, session), make_doc(source_url=url))

    assert "example.org" not in str(caught.value)
    assert session.statements == []


def test_a_url_of_the_longest_length_is_saved(monkeypatch: pytest.MonkeyPatch) -> None:
    session = FakeSession(None)

    make_store(monkeypatch, session).save_document(
        make_doc(source_url=URL.ljust(MAX_SOURCE_URL_CHARS, "x"))
    )

    assert session.commits == 1


def test_the_url_limit_is_the_column_length() -> None:
    column = cast(String, LegalDocument.__table__.c.source_url.type)
    assert column.length == MAX_SOURCE_URL_CHARS


def test_a_lookup_compares_the_hash_and_the_url(monkeypatch: pytest.MonkeyPatch) -> None:
    """Two URLs with one MD5 never match each other's row."""
    session = FakeSession(None)

    make_store(monkeypatch, session).upsert_document_by_source_url(make_doc(source_url=URL))

    for statement in session.statements[:2]:
        assert "md5(legal_document.source_url_norm) = md5(" in statement
        assert "AND legal_document.source_url_norm = " in statement


def test_another_integrity_error_is_not_mapped(monkeypatch: pytest.MonkeyPatch) -> None:
    session = FakeSession(None, commit_error=_integrity_error("ck_legal_document_status"))

    with pytest.raises(IntegrityError):
        make_store(monkeypatch, session).save_document(make_doc())

    assert session.rollbacks == 1


def test_setting_the_url_sets_the_normalized_url() -> None:
    row = LegalDocument(id="d", source_url=URL)
    assert row.source_url_norm == "https://example.org/Secret"

    row.source_url = "HTTPS://Example.org/b/"
    assert row.source_url_norm == "https://example.org/b"
    assert row.source_url == "HTTPS://Example.org/b/"


def test_a_web_page_does_not_replace_a_legal_source(monkeypatch: pytest.MonkeyPatch) -> None:
    row = LegalDocument(id="d1", title="t", content="old", source="sejm_eli", source_url=URL)
    session = FakeSession(row)
    store = make_store(monkeypatch, session)

    with pytest.raises(StoreDocumentSourceError):
        store.upsert_document_by_source_url(make_doc(source_url=URL, source="web", content="new"))

    assert (row.content, session.commits) == ("old", 0)

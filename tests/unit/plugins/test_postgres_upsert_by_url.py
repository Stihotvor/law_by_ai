"""Retry and error mapping of a save by source URL, with a fake session (unit level)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from fakes.postgres_session import FakeSession, make_doc, make_store
from sqlalchemy.exc import IntegrityError

from core.documents import SavedDocument, SaveOutcome
from data.models import LegalDocument
from plugins.relational_db.postgres import (
    SOURCE_URL_INDEX,
    UPSERT_ATTEMPTS,
    StoreDocumentDuplicateError,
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


@pytest.mark.parametrize(("content", "status"), [("old", "approved"), ("changed", "needs_review")])
def test_a_known_url_updates_the_row(
    monkeypatch: pytest.MonkeyPatch, content: str, status: str
) -> None:
    row = LegalDocument(id="d1", title="t", content="old", source_url=URL, status="approved")
    row.is_processed = True
    session = FakeSession(row)

    saved = make_store(monkeypatch, session).upsert_document_by_source_url(
        make_doc(source_url=URL, title="t2", content=content)
    )

    assert saved == SavedDocument("d1", SaveOutcome.UPDATED)
    assert (row.title, row.content, row.status) == ("t2", content, status)
    assert row.is_processed is (content == "old")  # new text must be indexed again
    assert session.added == []
    assert "FOR UPDATE" in session.statements[0]


def test_an_empty_url_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    session = FakeSession(None)

    with pytest.raises(ValueError, match="source_url"):
        make_store(monkeypatch, session).upsert_document_by_source_url(make_doc(source_url=" "))

    assert session.statements == []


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

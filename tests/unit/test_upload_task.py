"""Celery task ``save_upload``: the store and the slot are faked, the parsers are real."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any
from unittest.mock import MagicMock

import pytest

from agents.fetch.formats._safety import EncryptedDocumentError, NoTextLayerError
from agents.fetch.formats.base import TextLimitError, UnsupportedFormatError
from agents.fetch.ocr.errors import (
    OcrConfigError,
    OcrDisabledError,
    OcrInputError,
    OcrProviderError,
)
from core.documents import SavedDocument, SaveOutcome
from core.source_url import upload_url
from core.upload import MAX_UPLOAD_BYTES, digest_of
from plugins.relational_db.postgres import StoreDocumentRejectedError
from tasks import fetch
from tasks.celery_app import app

DATA = b"Art. 1. Tekst ustawy."
DIGEST = digest_of(DATA)


@pytest.fixture(autouse=True)
def eager() -> Iterator[None]:
    old = (app.conf.task_always_eager, app.conf.task_eager_propagates)
    app.conf.task_always_eager = True
    app.conf.task_eager_propagates = True
    yield
    app.conf.task_always_eager, app.conf.task_eager_propagates = old


@pytest.fixture(autouse=True)
def slot(monkeypatch: pytest.MonkeyPatch) -> dict[str, bytes]:
    held = {DIGEST: DATA}
    monkeypatch.setattr(fetch, "take_upload", lambda digest: held.pop(digest, None))
    return held


@pytest.fixture(autouse=True)
def queued(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    ids: list[str] = []
    monkeypatch.setattr(fetch, "queue_document_index", lambda doc, tenant: ids.append(doc))
    return ids


@pytest.fixture(autouse=True)
def store(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    mock = MagicMock()
    mock.is_rejected.return_value = False
    mock.upsert_document_by_source_url.return_value = SavedDocument("doc-1", SaveOutcome.NEW)
    monkeypatch.setattr(fetch, "_make_store", lambda: mock)
    return mock


def _run(name: str = "Pismo.txt", digest: str = DIGEST) -> Any:
    return app.tasks["save_upload"].delay(name, digest).get()


def test_text_file_is_saved_for_review(store: MagicMock, queued: list[str]) -> None:
    result = _run("Pismo #1?.TXT")

    url = upload_url(DIGEST)
    assert result == {
        "status": "saved",
        "document_id": "doc-1",
        "source_url": url,
        "title": "Pismo #1?",
    }
    document, tenant = store.upsert_document_by_source_url.call_args.args
    assert (document["source"], document["source_url"], tenant) == ("upload", url, None)
    assert document["content"] == DATA.decode()
    assert document["metadata"] is None
    assert "status" not in document
    assert queued == ["doc-1"]


@pytest.mark.parametrize(
    ("name", "title"),
    [("\x07.txt", "Uploaded file"), ("a\nb.txt", "ab"), ("x" * 600 + ".txt", "x" * 512)],
)
def test_title_comes_from_the_name(name: str, title: str) -> None:
    assert _run(name)["title"] == title


def test_same_text_again_is_not_indexed(store: MagicMock, queued: list[str]) -> None:
    store.upsert_document_by_source_url.return_value = SavedDocument("doc-1", SaveOutcome.UNCHANGED)

    assert _run()["status"] == "unchanged"
    assert queued == []


def test_dropped_bytes_save_nothing(store: MagicMock) -> None:
    assert _run(digest="0" * 64) == {"status": "upload_expired"}
    store.upsert_document_by_source_url.assert_not_called()


@pytest.mark.parametrize("name", ["page.html", "file", "a.exe"])
def test_other_kinds_are_refused(name: str, store: MagicMock) -> None:
    assert _run(name) == {"status": "upload_format"}
    store.upsert_document_by_source_url.assert_not_called()


def test_too_big_is_refused(slot: dict[str, bytes]) -> None:
    data = b"a" * (MAX_UPLOAD_BYTES + 1)
    slot[digest_of(data)] = data

    assert _run(digest=digest_of(data)) == {"status": "upload_too_big"}


def test_rejected_file_is_not_parsed(store: MagicMock, monkeypatch: pytest.MonkeyPatch) -> None:
    store.is_rejected.return_value = True
    monkeypatch.setattr(fetch, "_make_agent", MagicMock(side_effect=AssertionError))

    assert _run() == {"status": "upload_rejected"}


def test_rejection_during_the_save_is_reported(store: MagicMock) -> None:
    store.upsert_document_by_source_url.side_effect = StoreDocumentRejectedError("no")

    assert _run() == {"status": "upload_rejected"}


@pytest.mark.parametrize(
    ("error", "status"),
    [
        (EncryptedDocumentError("x"), "upload_encrypted"),
        (UnsupportedFormatError("x"), "upload_ole"),
        (TextLimitError("x"), "upload_too_long"),
        (NoTextLayerError("x"), "upload_empty"),
        (OcrDisabledError("x"), "upload_scan_off"),
        (OcrConfigError("x"), "upload_ocr_config"),
        (OcrInputError("x"), "upload_damaged"),
        (OcrProviderError("x"), "upload_ocr_failed"),
    ],
)
def test_unreadable_file_says_why(
    error: Exception, status: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    agent = MagicMock()
    agent.parse_document.side_effect = error
    monkeypatch.setattr(fetch, "_make_agent", lambda rejection: agent)

    assert _run() == {"status": status}
    agent.close.assert_called_once()


def test_binary_data_named_text_is_damaged(slot: dict[str, bytes]) -> None:
    slot[digest_of(b"a\x00b")] = b"a\x00b"

    assert _run(digest=digest_of(b"a\x00b")) == {"status": "upload_damaged"}


def test_blank_file_is_empty(slot: dict[str, bytes]) -> None:
    slot[digest_of(b" \n ")] = b" \n "

    assert _run(digest=digest_of(b" \n ")) == {"status": "upload_empty"}


def test_scanned_text_is_marked(store: MagicMock, monkeypatch: pytest.MonkeyPatch) -> None:
    agent = MagicMock()
    agent.parse_document.return_value = fetch.ParsedText(text="t", origin="scan")
    monkeypatch.setattr(fetch, "_make_agent", lambda rejection: agent)

    _run("skan.png")

    assert store.upsert_document_by_source_url.call_args.args[0]["metadata"] == {"origin": "scan"}

"""Task ``fetch_web_page`` with a faked store and fetcher: the result of each case."""

from datetime import UTC, datetime
from typing import Any, cast
from unittest.mock import MagicMock

import pytest

from agents.fetch.errors import SourceConfigError
from agents.fetch.web import WebPage, WebSkip
from core.documents import SavedDocument, SaveOutcome
from plugins.relational_db.postgres import StoreDocumentRejectedError, StoreDocumentSourceError
from tasks import fetch

URL = "https://example.pl/a"
FINAL = "https://example.pl/b"
PAGE = WebPage(title="T", text="T\nbody", url=FINAL, fetched_at=datetime.now(UTC))


@pytest.fixture
def store(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    mock = MagicMock()
    mock.is_rejected.return_value = False
    mock.upsert_document_by_source_url.return_value = SavedDocument("d1", SaveOutcome.NEW)
    monkeypatch.setattr(fetch, "_make_store", lambda: mock)
    return mock


@pytest.fixture
def queued(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    ids: list[str] = []
    monkeypatch.setattr(
        fetch, "_queue_index", lambda document_id, task=None: ids.append(document_id)
    )
    return ids


@pytest.fixture
def fetcher(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    mock = MagicMock()
    mock.__enter__.return_value = mock
    mock.fetch.return_value = PAGE
    monkeypatch.setattr(fetch, "build_web_fetcher", lambda: mock)
    return mock


def _run(url: str = URL) -> dict[str, str]:
    return cast(Any, fetch.fetch_web_page)(url)


def test_saved_page(store: MagicMock, fetcher: MagicMock, queued: list[str]) -> None:
    assert _run() == {"status": "saved", "document_id": "d1", "source_url": FINAL, "title": "T"}
    document = store.upsert_document_by_source_url.call_args.args[0]
    assert (document["source"], document["source_url"]) == ("web", FINAL)
    assert queued == ["d1"]


def test_unchanged_page_is_not_indexed(
    store: MagicMock, fetcher: MagicMock, queued: list[str]
) -> None:
    store.upsert_document_by_source_url.return_value = SavedDocument("d1", SaveOutcome.UNCHANGED)
    assert _run()["status"] == "unchanged"
    assert queued == []


def test_bad_address_touches_nothing(store: MagicMock, fetcher: MagicMock) -> None:
    assert _run("http://example.pl/a") == {"status": "invalid_url"}
    fetcher.fetch.assert_not_called()


@pytest.mark.parametrize("rejected", [URL, FINAL])
def test_rejected_url_is_skipped(store: MagicMock, fetcher: MagicMock, rejected: str) -> None:
    store.is_rejected.side_effect = lambda url: url == rejected
    assert _run() == {"status": "skipped", "source_url": rejected}
    store.upsert_document_by_source_url.assert_not_called()


def test_private_address(store: MagicMock, fetcher: MagicMock) -> None:
    fetcher.fetch.side_effect = SourceConfigError("host is not public")
    assert _run() == {"status": "blocked", "source_url": URL}


def test_skip_reason_is_the_status(store: MagicMock, fetcher: MagicMock) -> None:
    fetcher.fetch.return_value = WebSkip(reason="robots_disallowed", url=URL)
    assert _run() == {"status": "robots_disallowed", "source_url": URL}


@pytest.mark.parametrize("text", ["", "T"])
def test_page_without_text(store: MagicMock, fetcher: MagicMock, text: str) -> None:
    fetcher.fetch.return_value = PAGE.model_copy(update={"text": text})
    assert _run() == {"status": "empty", "source_url": FINAL}


@pytest.mark.parametrize(
    ("error", "status"),
    [
        (StoreDocumentRejectedError("d1"), "skipped"),
        (StoreDocumentSourceError("x"), "other_source"),
    ],
)
def test_store_refusal(store: MagicMock, fetcher: MagicMock, error: Exception, status: str) -> None:
    store.upsert_document_by_source_url.side_effect = error
    assert _run() == {"status": status, "source_url": FINAL}

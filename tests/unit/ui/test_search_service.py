"""Wiring of the hybrid search for the pages."""

from __future__ import annotations

from collections.abc import Iterator
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from config.settings import get_settings
from core.embeddings import EmbeddingClient
from core.search.cited_answers import CitedAnswerService
from core.search.hybrid import VECTOR_SOURCE, HybridSearch
from ui import search_service


@pytest.fixture(autouse=True)
def fresh() -> Iterator[None]:
    cached = search_service._embedder  # a test can replace the name
    cached.clear()
    get_settings.cache_clear()
    yield
    cached.clear()
    get_settings.cache_clear()


def test_the_query_client_has_the_short_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EMBEDDING_BASE_URL", "http://localhost:1/v1")
    monkeypatch.setenv("SEARCH_EMBEDDING_TIMEOUT", "2.5")
    client = search_service._embedder()
    assert isinstance(client, EmbeddingClient)
    assert client._timeout == 2.5
    client.close()


@pytest.mark.parametrize(
    ("key", "value"), [("EMBEDDING_BASE_URL", "nonsense"), ("EMBEDDING_BATCH_SIZE", "0")]
)
def test_bad_embedding_settings_only_turn_the_vector_search_off(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, key: str, value: str
) -> None:
    monkeypatch.setenv(key, value)
    reader, vectors = MagicMock(), MagicMock()
    reader.text_ranking.return_value = []
    found = HybridSearch(
        reader, search_service._embedder(), vectors, 0.3, foreign_min_similarity=0.72
    ).search("wniosek")
    assert found.unavailable == {VECTOR_SOURCE}
    reader.text_ranking.assert_called_once()
    vectors.nearest.assert_not_called()
    assert "embedding client not configured" in caplog.text


def test_get_answer_service_joins_the_shared_parts(monkeypatch: pytest.MonkeyPatch) -> None:
    store, embedder, vectors = MagicMock(), MagicMock(), MagicMock()
    monkeypatch.setattr(search_service, "get_store", lambda: store)
    monkeypatch.setattr(search_service, "_embedder", lambda: embedder)
    monkeypatch.setattr(search_service, "_vectors", lambda: vectors)
    monkeypatch.setenv("SEARCH_WEAK_MATCH_SIMILARITY", "0.6")
    service = search_service.get_answer_service()
    assert isinstance(service, CitedAnswerService)
    assert service._store is store.answer_store.return_value
    assert service._min_confidence == get_settings().min_confidence
    search = service._search
    assert isinstance(search, HybridSearch)
    assert search._reader is store.search_reader.return_value
    assert (search._embedder, search._vectors) == (embedder, vectors)
    assert search._min_similarity == get_settings().search_min_similarity
    assert search._weak_similarity == 0.6


@pytest.mark.parametrize(
    ("read", "expected"),
    [({"content": "Art. 1."}, "Art. 1."), (None, None), (RuntimeError("secret"), None)],
)
def test_the_answer_service_reads_the_text_for_the_label(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    read: object,
    expected: str | None,
) -> None:
    store = MagicMock()
    if isinstance(read, Exception):
        store.get_document.side_effect = read
    else:
        store.get_document.return_value = read
    monkeypatch.setattr(search_service, "get_store", lambda: store)
    monkeypatch.setattr(search_service, "_embedder", MagicMock())
    monkeypatch.setattr(search_service, "_vectors", MagicMock())
    service = search_service.get_answer_service()
    assert service._texts is not None
    assert service._texts("d") == expected
    assert "secret" not in caplog.text


def test_similar_documents_use_the_vectors_and_the_reader(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[tuple[object, ...]] = []
    reader = object()
    monkeypatch.setattr(search_service, "_vectors", lambda: "vectors")
    monkeypatch.setattr(
        search_service, "get_store", lambda: SimpleNamespace(search_reader=lambda: reader)
    )
    monkeypatch.setattr(search_service, "similar_documents", lambda *a: seen.append(a) or ())
    assert search_service.find_similar_documents("d1") == ()
    assert seen == [("d1", "vectors", reader)]

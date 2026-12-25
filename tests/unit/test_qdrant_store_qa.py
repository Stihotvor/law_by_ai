"""QA cases for qdrant-store that the other unit tests do not cover."""

from types import SimpleNamespace
from typing import Any

import pytest

import storage.qdrant as q
from core.security.tenant import reset_current_tenant
from storage.qdrant import SHARED, QdrantStore, VectorPoint

SIZE = 4
V = [0.1, 0.2, 0.3, 0.4]


class _Client:
    def __init__(self, **kwargs: Any) -> None:
        self.calls: list[str] = []

    def upsert(self, *a: Any, **kw: Any) -> None:
        self.calls.append("upsert")

    def query_points(self, *a: Any, **kw: Any) -> Any:
        self.calls.append("query_points")
        return SimpleNamespace(points=[])

    def close(self) -> None:
        pass


def _settings(url: str = "http://localhost:6333", key: str = "") -> Any:
    return SimpleNamespace(
        qdrant_url=url,
        qdrant_api_key=key,
        qdrant_allow_http_key=False,
        qdrant_collection="col",
        qdrant_vector_size=SIZE,
        embedding_model="model-a",
        embedding_document_prefix="text: ",
        qdrant_timeout=10.0,
    )


@pytest.fixture(autouse=True)
def _no_tenant() -> Any:
    reset_current_tenant()
    yield
    reset_current_tenant()


@pytest.fixture
def store(monkeypatch: pytest.MonkeyPatch) -> QdrantStore:
    monkeypatch.setattr(q, "QdrantClient", _Client)
    return QdrantStore(_settings())


def _calls(s: QdrantStore) -> list[str]:
    return s._client.calls  # type: ignore[attr-defined]


def test_qa_017_wrong_length_upsert(store: QdrantStore) -> None:
    with pytest.raises(ValueError, match="vector length must be 4"):
        store.upsert([VectorPoint("c", [0.1, 0.2, 0.3], {})], tenant_id="A")
    assert _calls(store) == []


def test_qa_018_wrong_length_search(store: QdrantStore) -> None:
    with pytest.raises(ValueError, match="vector length must be 4"):
        store.search([0.1] * 5)
    assert _calls(store) == []


def test_qa_019_nan_upsert(store: QdrantStore) -> None:
    with pytest.raises(ValueError, match="finite numbers"):
        store.upsert([VectorPoint("c", [0.1, float("nan"), 0.2, 0.3], {})], tenant_id="A")
    assert _calls(store) == []


def test_qa_020_inf_search(store: QdrantStore) -> None:
    with pytest.raises(ValueError, match="finite numbers"):
        store.search([float("inf"), 0.0, 0.0, 0.0])
    assert _calls(store) == []


def test_qa_039_shared_marker_on_search(store: QdrantStore) -> None:
    with pytest.raises(ValueError, match="tenant_id must match"):
        store.search(V, tenant_id=SHARED)  # type: ignore[arg-type]
    assert _calls(store) == []


def test_qa_040_shared_literal_search(store: QdrantStore) -> None:
    with pytest.raises(ValueError, match="tenant_id must match"):
        store.search(V, tenant_id="*shared*")
    assert _calls(store) == []


def test_qa_041_shared_literal_upsert(store: QdrantStore) -> None:
    with pytest.raises(ValueError, match="tenant_id must match"):
        store.upsert([VectorPoint("c", V, {})], tenant_id="*shared*")
    assert _calls(store) == []


@pytest.mark.parametrize("bad", ["", "a b", "tenant/1", "a" * 65, 7])
def test_qa_042_invalid_tenant_ids(store: QdrantStore, bad: Any) -> None:
    with pytest.raises(ValueError, match="tenant_id must match"):
        store.search(V, tenant_id=bad)
    assert _calls(store) == []


@pytest.mark.parametrize("good", ["a" * 64, "Tenant_1-x"])
def test_qa_043_valid_tenant_ids(store: QdrantStore, good: str) -> None:
    assert store.upsert([VectorPoint("c", V, {})], tenant_id=good) == 1


def test_qa_046_non_str_status_upsert(store: QdrantStore) -> None:
    with pytest.raises(ValueError, match="payload status must be a non-empty str"):
        store.upsert([VectorPoint("c", V, {"status": 3})], tenant_id="A")
    assert _calls(store) == []


def test_qa_053_key_over_http_loopback(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(q, "QdrantClient", _Client)
    QdrantStore(_settings("http://127.0.0.1:6333", "k1")).close()


def test_qa_054_key_over_https(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(q, "QdrantClient", _Client)
    QdrantStore(_settings("https://qdrant.example:6333", "k1")).close()


@pytest.mark.parametrize("raw", ["0", "-3", "abc"])
def test_qa_055_invalid_vector_size(monkeypatch: pytest.MonkeyPatch, raw: str) -> None:
    from config.settings import Settings

    monkeypatch.setenv("QDRANT_VECTOR_SIZE", raw)
    with pytest.raises(ValueError, match="QDRANT_VECTOR_SIZE"):
        _ = Settings().qdrant_vector_size


@pytest.mark.parametrize("raw", ["0", "-1", "abc"])
def test_qa_056_invalid_timeout(monkeypatch: pytest.MonkeyPatch, raw: str) -> None:
    from config.settings import Settings

    monkeypatch.setenv("QDRANT_TIMEOUT", raw)
    with pytest.raises(ValueError, match="QDRANT_TIMEOUT"):
        _ = Settings().qdrant_timeout

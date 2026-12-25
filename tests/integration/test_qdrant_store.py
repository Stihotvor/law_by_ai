"""Integration tests for QdrantStore against a real Qdrant (``QDRANT_URL``)."""

from __future__ import annotations

import uuid
from collections.abc import Iterator

import pytest
from factories.vectors import drop_vectors
from qdrant_client import QdrantClient
from qdrant_client.http.exceptions import UnexpectedResponse

from config.settings import Settings
from core.security import PrincipalRequiredError, tenant_context
from storage.qdrant import SHARED, QdrantStore, VectorPoint, VectorStoreError

pytestmark = pytest.mark.integration

SIZE = 4
# (chunk_id, tenant, area); tenant None means shared.
SEED: list[tuple[str, str | None, str]] = [
    ("a-tax-1", "A", "tax"),
    ("a-fam-1", "A", "family"),
    ("a-tax-2", "A", "tax"),
    ("b-tax-1", "B", "tax"),
    ("b-fam-1", "B", "family"),
    ("b-tax-2", "B", "tax"),
    ("s-tax-1", None, "tax"),
    ("s-fam-1", None, "family"),
]


def _vector(index: int) -> list[float]:
    vec = [0.1, 0.1, 0.1, 0.1]
    vec[index % SIZE] = 1.0 + index
    return vec


def _point(chunk_id: str, index: int, area: str = "tax") -> VectorPoint:
    return VectorPoint(chunk_id=chunk_id, vector=_vector(index), payload={"area": area})


@pytest.fixture
def collection(monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    """Unique collection name per test; dropped at teardown."""
    name = f"it_{uuid.uuid4().hex}"
    monkeypatch.setenv("QDRANT_COLLECTION", name)
    monkeypatch.setenv("QDRANT_VECTOR_SIZE", str(SIZE))
    yield name
    cfg = Settings()
    client = QdrantClient(url=cfg.qdrant_url, api_key=cfg.qdrant_api_key or None)
    try:
        drop_vectors(client, name)
    finally:
        client.close()


@pytest.fixture
def store(collection: str) -> Iterator[QdrantStore]:
    """Store with its collection created."""
    with QdrantStore(Settings()) as s:
        s.ensure_collection()
        yield s


@pytest.fixture
def seeded(store: QdrantStore) -> QdrantStore:
    """Store holding tenants A, B and shared points in areas tax and family."""
    for index, (chunk_id, tenant, area) in enumerate(SEED):
        point = _point(chunk_id, index, area)
        store.upsert([point], tenant_id=SHARED if tenant is None else tenant)
    return store


def _ids(prefix: str) -> set[str]:
    return {c for c, _, _ in SEED if c.startswith(prefix)}


def test_count_after_upsert(store: QdrantStore) -> None:
    points = [_point(f"p{i}", i) for i in range(10)]
    store.upsert(points, tenant_id="A")
    assert store.count(tenant_id="A") == 10


def test_top1_is_query_vector(store: QdrantStore) -> None:
    points = [_point(f"p{i}", i) for i in range(10)]
    store.upsert(points, tenant_id="A")
    hits = store.search(_vector(3), limit=1, tenant_id="A")
    assert [h.chunk_id for h in hits] == ["p3"]


def test_facet_area_tax(seeded: QdrantStore) -> None:
    hits = seeded.search(_vector(0), limit=20, facets={"area": "tax"}, tenant_id="A")
    assert hits
    assert all(h.payload["area"] == "tax" for h in hits)


def test_tenant_a_never_sees_tenant_b(seeded: QdrantStore) -> None:
    allowed = _ids("a-") | _ids("s-")
    for facets in (None, {"area": "tax"}, {"area": "family"}):
        hits = seeded.search(_vector(0), limit=20, facets=facets, tenant_id="A")
        ids = {h.chunk_id for h in hits}
        assert hits
        assert not ids & _ids("b-")
        assert ids <= allowed
    with tenant_context("A"):
        ids = {h.chunk_id for h in seeded.search(_vector(0), limit=20)}
    assert not ids & _ids("b-")


def test_count_follows_same_rule(seeded: QdrantStore) -> None:
    with tenant_context("A"):
        assert seeded.count() == 5
        assert seeded.count(facets={"area": "tax"}) == 3
        assert seeded.count(facets={"area": "family"}) == 2


def test_no_tenant_reads_shared_only(seeded: QdrantStore) -> None:
    with tenant_context(None):
        hits = seeded.search(_vector(0), limit=20)
        assert {h.chunk_id for h in hits} == _ids("s-")
        assert seeded.count() == 2
        assert seeded.count(facets={"area": "tax"}) == 1


def test_reupsert_replaces(store: QdrantStore) -> None:
    store.upsert([_point("dup", 1, "tax")], tenant_id="A")
    store.upsert([_point("dup", 1, "family")], tenant_id="A")
    assert store.count(tenant_id="A") == 1
    hits = store.search(_vector(1), limit=5, tenant_id="A")
    assert [(h.chunk_id, h.payload["area"]) for h in hits] == [("dup", "family")]


def test_same_chunk_id_other_tenant_does_not_overwrite(store: QdrantStore) -> None:
    store.upsert([_point("dup", 1, "tax")], tenant_id="A")
    store.upsert([_point("dup", 2, "family")], tenant_id="B")
    assert store.count(tenant_id="A") == 1
    hits = store.search(_vector(1), limit=5, tenant_id="A")
    assert [(h.chunk_id, h.payload["area"]) for h in hits] == [("dup", "tax")]


def test_ensure_collection_idempotent(store: QdrantStore) -> None:
    store.upsert([_point(f"p{i}", i) for i in range(3)], tenant_id="A")
    store.ensure_collection()
    assert store.count(tenant_id="A") == 3


def test_size_mismatch_keeps_collection(
    store: QdrantStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    store.upsert([_point(f"p{i}", i) for i in range(3)], tenant_id="A")
    monkeypatch.setenv("QDRANT_VECTOR_SIZE", str(SIZE + 4))
    with QdrantStore(Settings()) as other, pytest.raises(VectorStoreError):
        other.ensure_collection()
    assert store.count(tenant_id="A") == 3


def test_write_with_no_tenant(store: QdrantStore) -> None:
    with tenant_context(None), pytest.raises(PrincipalRequiredError):
        store.upsert([_point("x", 0)])
    assert store.count(tenant_id="A") == 0


def test_list_facet(seeded: QdrantStore) -> None:
    hits = seeded.search(_vector(0), limit=20, facets={"area": ["tax", "family"]}, tenant_id="A")
    assert {h.payload["area"] for h in hits} == {"tax", "family"}


@pytest.mark.security
@pytest.mark.parametrize("key", [None, "wrong-key"])
def test_server_refuses_a_request_without_the_right_key(key: str | None) -> None:
    cfg = Settings()
    if not cfg.qdrant_api_key:
        pytest.skip("the server under test runs without a key")
    client = QdrantClient(url=cfg.qdrant_url, api_key=key)
    try:
        with pytest.raises(UnexpectedResponse) as info:
            client.get_collections()
    finally:
        client.close()
    assert info.value.status_code == 401

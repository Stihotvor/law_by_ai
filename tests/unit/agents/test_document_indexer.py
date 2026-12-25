"""``DocumentIndexer`` with in-memory stores: order of the steps, repeats and races."""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from typing import Any, cast

import pytest

from agents.document_indexer import DocumentChangedError, DocumentIndexer, IndexResult
from core.chunks import DocumentChunk, DocumentState, IndexableDocument
from core.security.tenant import SHARED
from storage.qdrant import QdrantStore, VectorPoint

ID = "doc-1"
LONG = "Rodzic składa wniosek o świadczenie. " * 120


class FakeDocuments:
    """One document row; ``on_state`` runs before each state read."""

    def __init__(self, content: str = LONG, tenant_id: str | None = None) -> None:
        self.row: dict[str, Any] | None = {
            "id": ID,
            "content": content,
            "source_url": "https://example.invalid/a",
        }
        self.tenant_id = tenant_id
        self.status = "needs_review"
        self.is_processed = False
        self.chunks: list[DocumentChunk] = []
        self.on_state: Callable[[], None] = lambda: None
        self.locked = False
        self.synced = 0

    @contextmanager
    def exclusive(self, document_id: str) -> Iterator[None]:
        self.locked = True
        yield
        self.locked = False

    def load(self, document_id: str) -> IndexableDocument | None:
        assert self.locked
        if self.row is None:
            return None
        return IndexableDocument(self.row, self.tenant_id, self.row["content"], self.is_processed)

    def state(self, document_id: str) -> DocumentState | None:
        self.on_state()
        return None if self.row is None else DocumentState(self.status, area="family")

    def sync_facets(self, document_id: str) -> None:
        self.synced += 1

    def replace(self, document_id: str, chunks: Sequence[DocumentChunk]) -> None:
        if self.row is None:
            raise LookupError(document_id)
        self.chunks = list(chunks)

    def mark_processed(self, document_id: str, content_hash: str) -> bool:
        if self.row is None or self.row["content"] != content_hash:
            return False
        self.is_processed = True
        return True


class FakeEmbedder:
    batch_size = 2

    def __init__(self) -> None:
        self.batches: list[int] = []
        self.fail_at: int | None = None

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        if self.fail_at == len(self.batches):
            raise ConnectionError("down")
        self.batches.append(len(texts))
        return [[float(len(t))] for t in texts]


class FakeVectors:
    """Points by position, with the calls that the indexer uses."""

    def __init__(self) -> None:
        self.points: dict[int, dict[str, Any]] = {}
        self.tenants: set[object] = set()

    def upsert(self, points: Sequence[VectorPoint], *, tenant_id: object) -> None:
        self.tenants.add(tenant_id)
        for point in points:
            position = point.payload["position"]
            assert isinstance(position, int)
            self.points[position] = dict(point.payload)

    def delete_document(self, document_id: str, *, from_position: int = 0) -> None:
        self.points = {p: v for p, v in self.points.items() if p < from_position}

    def set_document_facets(self, document_id: str, facets: Mapping[str, str | None]) -> None:
        for payload in self.points.values():
            payload.update(facets)

    def set_document_hash(self, document_id: str, content_hash: str) -> None:
        for payload in self.points.values():
            payload["content_hash"] = content_hash

    def has_document(self, document_id: str, content_hash: str) -> bool:
        return self.points.get(0, {}).get("content_hash") == content_hash

    def statuses(self) -> set[Any]:
        return {p.get("status") for p in self.points.values()}


class Rig:
    def __init__(self, documents: FakeDocuments) -> None:
        self.documents = documents
        self.embedder = FakeEmbedder()
        self.vectors = FakeVectors()
        self.indexer = DocumentIndexer(documents, self.embedder, cast(QdrantStore, self.vectors))


@pytest.fixture
def rig() -> Rig:
    return Rig(FakeDocuments())


def test_a_pending_document_gets_one_point_per_chunk(rig: Rig) -> None:
    assert rig.indexer.index(ID) is IndexResult.INDEXED

    count = len(rig.documents.chunks)
    assert count > 2
    assert sorted(rig.vectors.points) == list(range(count))
    assert rig.vectors.points[0] == {
        "document_id": ID,
        "position": 0,
        "content_hash": LONG,
        "status": "needs_review",
        "area": "family",
        "jurisdiction": None,
        "type": None,
    }
    assert max(rig.embedder.batches) == 2
    assert sum(rig.embedder.batches) == count
    assert rig.documents.is_processed
    assert rig.vectors.tenants == {SHARED}


def test_points_of_a_tenant_document_get_its_tenant() -> None:
    rig = Rig(FakeDocuments(tenant_id="t-1"))
    rig.indexer.index(ID)
    assert rig.vectors.tenants == {"t-1"}


def test_a_second_run_copies_the_status_and_embeds_nothing(rig: Rig) -> None:
    rig.indexer.index(ID)
    embedded = list(rig.embedder.batches)
    rig.documents.status = "approved"

    assert rig.indexer.index(ID) is IndexResult.SYNCED

    assert rig.vectors.statuses() == {"approved"}
    assert rig.embedder.batches == embedded


def test_a_shorter_text_leaves_no_old_points(rig: Rig) -> None:
    rig.indexer.index(ID)
    assert rig.documents.row is not None
    rig.documents.row["content"] = "Krótki tekst."
    rig.documents.is_processed = False

    rig.indexer.index(ID)

    assert list(rig.vectors.points) == [0]


def test_a_failed_batch_leaves_the_document_pending_and_a_repeat_completes_it(rig: Rig) -> None:
    rig.embedder.fail_at = 1
    with pytest.raises(ConnectionError):
        rig.indexer.index(ID)
    assert not rig.documents.is_processed
    assert rig.vectors.statuses() == {None}  # half-written points match no status filter

    rig.embedder.fail_at = None
    assert rig.indexer.index(ID) is IndexResult.INDEXED
    assert len(rig.vectors.points) == len(rig.documents.chunks)


def test_a_missing_document_loses_its_points(rig: Rig) -> None:
    rig.indexer.index(ID)
    rig.documents.row = None
    assert rig.indexer.index(ID) is IndexResult.REMOVED
    assert rig.vectors.points == {}


def test_a_document_deleted_before_the_chunks_are_stored(rig: Rig) -> None:
    rig.vectors.points = {0: {}}
    original = rig.documents.replace

    def deleted(document_id: str, chunks: Sequence[DocumentChunk]) -> None:
        rig.documents.row = None
        original(document_id, chunks)

    rig.documents.replace = deleted  # type: ignore[method-assign]
    assert rig.indexer.index(ID) is IndexResult.REMOVED
    assert rig.vectors.points == {}


@pytest.mark.parametrize("processed", [False, True])
def test_a_document_deleted_during_the_sync(rig: Rig, processed: bool) -> None:
    rig.vectors.points = {0: {}}
    rig.documents.is_processed = processed
    reads = 0

    def delete_at_second_read() -> None:
        nonlocal reads
        reads += 1
        if reads == 2:
            rig.documents.row = None

    rig.documents.on_state = delete_at_second_read
    assert rig.indexer.index(ID) is IndexResult.REMOVED
    assert rig.vectors.points == {}


def test_an_approval_during_the_sync_wins(rig: Rig) -> None:
    reads = 0

    def approve_at_second_read() -> None:
        nonlocal reads
        reads += 1
        if reads == 2:
            rig.documents.status = "approved"

    rig.documents.on_state = approve_at_second_read
    rig.indexer.index(ID)
    assert rig.vectors.statuses() == {"approved"}


def test_a_text_changed_during_the_run_raises_and_stays_pending(rig: Rig) -> None:
    def change() -> None:
        assert rig.documents.row is not None
        rig.documents.row["content"] = "Nowy tekst."

    rig.documents.on_state = change
    with pytest.raises(DocumentChangedError, match=ID):
        rig.indexer.index(ID)
    assert not rig.documents.is_processed


# -- copy to a collection that is not live ------------------------------------------


def test_copy_embeds_a_processed_document_once(rig: Rig) -> None:
    rig.documents.is_processed = True
    assert rig.indexer.copy(ID) is IndexResult.INDEXED
    calls = len(rig.embedder.batches)
    assert calls > 1
    assert rig.vectors.statuses() == {"needs_review"}

    rig.documents.status = "approved"
    assert rig.indexer.copy(ID) is IndexResult.SYNCED
    assert len(rig.embedder.batches) == calls
    assert rig.vectors.statuses() == {"approved"}


def test_copy_leaves_the_state_of_the_live_collection(rig: Rig) -> None:
    rig.indexer.copy(ID)
    assert not rig.documents.is_processed
    assert rig.documents.chunks == []


def test_copy_embeds_a_changed_or_interrupted_document_again(rig: Rig) -> None:
    rig.indexer.copy(ID)
    assert rig.documents.row is not None
    rig.documents.row["content"] = "Nowy tekst."
    rig.embedder.fail_at = len(rig.embedder.batches)
    with pytest.raises(ConnectionError):
        rig.indexer.copy(ID)
    rig.embedder.fail_at = None
    assert rig.indexer.copy(ID) is IndexResult.INDEXED
    assert sorted(rig.vectors.points) == [0]


def test_copy_of_an_empty_text_is_never_new() -> None:
    rig = Rig(FakeDocuments(content=" "))
    assert rig.indexer.copy(ID) is IndexResult.SYNCED


def test_copy_removes_the_points_of_a_lost_document(rig: Rig) -> None:
    rig.indexer.copy(ID)
    rig.documents.row = None
    assert rig.indexer.copy(ID) is IndexResult.REMOVED
    assert rig.vectors.points == {}


def test_copy_removes_a_document_that_is_deleted_during_the_run(rig: Rig) -> None:
    def delete() -> None:
        rig.documents.row = None

    rig.documents.on_state = delete
    assert rig.indexer.copy(ID) is IndexResult.REMOVED
    assert rig.vectors.points == {}

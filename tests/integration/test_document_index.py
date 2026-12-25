"""Index tasks with a real PostgreSQL and a real Qdrant. Only the embedding model is fake."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from celery.app.trace import trace_task
from factories.scratch_db import tenant_sql
from factories.vectors import drop_vectors
from fakes.embeddings import FakeEmbeddings, embedding_server
from qdrant_client.models import FieldCondition, Filter, MatchAny
from sqlalchemy import create_engine, text

from config.settings import Settings, get_settings
from core.content_hash import text_digest
from core.security import ADMIN, RequestPrincipal, principal_context, tenant_context
from plugins.relational_db.postgres import PostgreSQLStore
from storage.advisory_lock import AdvisoryLockTimeout
from storage.qdrant import QdrantStore, VectorStoreError
from tasks import failures, fetch, index
from tasks.celery_app import app

pytestmark = pytest.mark.integration

SIZE = 64
LONG = "Rodzic składa wniosek o świadczenie na dziecko. " * 120
ADMIN_USER = RequestPrincipal(email="admin@example.invalid", role=ADMIN)


@pytest.fixture
def server(postgres_url: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeEmbeddings]:
    """Fake embedding server and a collection of its own; the tasks build their clients anew."""
    collection = f"it_{uuid.uuid4().hex}"
    with embedding_server(SIZE) as state:
        monkeypatch.setenv("QDRANT_COLLECTION", collection)
        monkeypatch.setenv("QDRANT_VECTOR_SIZE", str(SIZE))
        monkeypatch.setenv("EMBEDDING_BASE_URL", state.base_url)
        monkeypatch.setenv("EMBEDDING_BATCH_SIZE", "2")
        get_settings.cache_clear()
        fetch._close_store()
        index._close_clients()
        try:
            yield state
        finally:
            index._close_clients()
            fetch._close_store()
            with QdrantStore(Settings()) as store:
                drop_vectors(store._client, collection)
            monkeypatch.undo()
            get_settings.cache_clear()


@pytest.fixture
def store(server: FakeEmbeddings) -> Iterator[PostgreSQLStore]:
    task: Any = index.index_document
    s = PostgreSQLStore(on_document_approved=task, on_document_deleted=task)
    s.initialize()
    yield s
    s.close()


@pytest.fixture
def doc_id(store: PostgreSQLStore) -> Iterator[str]:
    value = f"index-{uuid.uuid4().hex}"
    store.save_document(_document(value, LONG))
    yield value
    engine = create_engine(get_settings().postgres_owner_url)
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM legal_document WHERE id = :i"), {"i": value})
        conn.execute(text("DELETE FROM rejected_document WHERE document_id = :i"), {"i": value})
    engine.dispose()


def _document(document_id: str, content: str) -> dict[str, object]:
    return {
        "id": document_id,
        "title": "Ustawa",
        "content": content,
        "source": "test",
        "source_url": f"https://example.invalid/{document_id}",
    }


def _count(status: str | None = None) -> int:
    with QdrantStore(Settings()) as vectors:
        if status is None:
            return vectors.count()
        match = FieldCondition(key="status", match=MatchAny(any=[status]))
        found = vectors._client.count(
            vectors._collection, count_filter=Filter(must=[match]), exact=True
        )
        return found.count


def _processed(store: PostgreSQLStore, document_id: str) -> bool:
    found = store.chunk_store().load(document_id)
    assert found is not None
    return found.is_processed


def test_index_then_approve(store: PostgreSQLStore, doc_id: str, server: FakeEmbeddings) -> None:
    assert index.index_document(doc_id) == "indexed"
    chunks = store.chunk_store().list_for_document(doc_id)
    assert len(chunks) > 2
    assert max(server.batches) == 2
    assert _count() == _count("needs_review") == len(chunks)
    assert _processed(store, doc_id)

    calls = len(server.batches)
    with principal_context(ADMIN_USER):
        store.approve(doc_id, expected_hash=text_digest(LONG))

    assert _count("approved") == len(chunks)
    assert _count("needs_review") == 0
    assert len(server.batches) == calls  # an approval embeds nothing


def test_changed_text_is_indexed_again_without_old_points(
    store: PostgreSQLStore, doc_id: str
) -> None:
    index.index_document(doc_id)
    store.save_document(_document(doc_id, "Krótki tekst."))
    assert not _processed(store, doc_id)
    assert index.index_document(doc_id) == "indexed"
    assert _count() == 1


def test_a_down_model_leaves_the_document_pending_and_a_repeat_completes_it(
    store: PostgreSQLStore, doc_id: str, server: FakeEmbeddings
) -> None:
    server.status = 503
    task: Any = index.index_document
    result = task.apply(args=[doc_id], retries=index.MAX_RETRIES)
    assert result.failed()
    assert not _processed(store, doc_id)

    server.status = 200
    assert index.index_document(doc_id) == "indexed"
    assert _count() == len(store.chunk_store().list_for_document(doc_id))


def test_backfill_twice_gives_the_same_points(
    store: PostgreSQLStore, doc_id: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[str] = []

    def run_now(document_id: str) -> None:
        # Other tests share the database, so only this document is indexed.
        seen.append(document_id)
        if document_id == doc_id:
            index.index_document(document_id)

    monkeypatch.setattr(index, "queue_document_index", run_now)
    monkeypatch.setattr(index, "PAGE", 1)
    index.backfill_document_vectors()
    first = _count()
    assert first > 0
    index.backfill_document_vectors()
    assert _count() == first
    assert seen.count(doc_id) == 2


def test_points_of_a_tenant_document_are_only_for_that_tenant(tenant_doc: str) -> None:
    index.index_document(tenant_doc)
    with QdrantStore(Settings()) as vectors:
        assert vectors.count() == 0
        with tenant_context("tenant-b"):
            assert vectors.count() == 0
        with tenant_context("tenant-a"):
            assert vectors.count() == 1


def test_an_approval_with_an_area_reaches_the_chunks_and_the_points(
    store: PostgreSQLStore, doc_id: str, server: FakeEmbeddings
) -> None:
    index.index_document(doc_id)
    calls = len(server.batches)
    with principal_context(ADMIN_USER):
        store.approve(doc_id, "family", expected_hash=text_digest(LONG))

    chunks = store.chunk_store().list_for_document(doc_id)
    assert {chunk.area for chunk in chunks} == {"family"}
    with QdrantStore(Settings()) as vectors:
        assert vectors.count(facets={"area": "family", "status": "approved"}) == len(chunks)
        assert vectors.count(facets={"area": "taxes"}) == 0
    assert len(server.batches) == calls


@pytest.fixture
def tenant_doc(store: PostgreSQLStore) -> Iterator[str]:
    """A document of ``tenant-a``."""
    value = f"index-{uuid.uuid4().hex}"
    store.save_document(_document(value, "Tekst najemcy."), tenant_id="tenant-a")
    yield value
    store.delete_document(value, tenant_id="tenant-a")


@pytest.mark.parametrize("caller", [None, "tenant-a", "tenant-b"])
def test_the_worker_indexes_a_document_of_any_tenant(
    store: PostgreSQLStore, tenant_doc: str, caller: str | None
) -> None:
    """Row level security hides the row from another caller; it must not look deleted."""
    with tenant_context(caller):
        assert index.index_document(tenant_doc) == "indexed"
        assert index.index_document(tenant_doc) == "synced"
    with tenant_context("tenant-a"):
        assert _count() == 1


def test_the_backfill_sees_documents_of_every_tenant(
    store: PostgreSQLStore, tenant_doc: str
) -> None:
    documents = store.chunk_store()
    assert tenant_doc in documents.document_ids(limit=10_000)
    assert documents.document_ids(after=tenant_doc[:-1], limit=1) == [tenant_doc]
    assert documents.tenants([tenant_doc, "gone"]) == {tenant_doc: "tenant-a"}


def test_a_hidden_document_is_not_missing(store: PostgreSQLStore, tenant_doc: str) -> None:
    """The backfill removes vectors of missing documents, so a hidden one must not count."""
    assert store.chunk_store().missing(["gone", tenant_doc]) == ["gone"]


def test_chunks_of_a_tenant_document_are_hidden_from_another_tenant(
    store: PostgreSQLStore, tenant_doc: str
) -> None:
    index.index_document(tenant_doc)
    documents = store.chunk_store()
    assert documents.list_for_document(tenant_doc) == []
    with tenant_context("tenant-b"):
        assert documents.list_for_document(tenant_doc) == []
    with tenant_context("tenant-a"):
        assert [c.text for c in documents.list_for_document(tenant_doc)] == ["Tekst najemcy."]


def test_two_runs_on_one_document_do_not_overlap(
    store: PostgreSQLStore, doc_id: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("plugins.relational_db.chunks.LOCK_WAIT_SECONDS", 0.1)
    documents = store.chunk_store()
    with documents.exclusive(doc_id):
        with documents.exclusive("another"):
            pass
        with pytest.raises(AdvisoryLockTimeout), documents.exclusive(doc_id):
            pass
    with documents.exclusive(doc_id):
        pass


def test_a_rejected_document_has_no_points(store: PostgreSQLStore, doc_id: str) -> None:
    index.index_document(doc_id)
    assert _count() >= 3
    with principal_context(ADMIN_USER):
        store.reject(doc_id)
    assert _count() == 0


def test_a_deleted_document_has_no_points(store: PostgreSQLStore, doc_id: str) -> None:
    index.index_document(doc_id)
    store.delete_document(doc_id)
    assert _count() == 0


def test_backfill_removes_points_of_a_lost_delete_event(
    store: PostgreSQLStore, doc_id: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    index.index_document(doc_id)
    silent = PostgreSQLStore()
    silent.initialize()
    silent.delete_document(doc_id)
    silent.close()
    assert _count() >= 3

    def run_now(document_id: str) -> None:
        if document_id == doc_id:
            index.index_document(document_id)

    monkeypatch.setattr(index, "queue_document_index", run_now)
    index.backfill_document_vectors()
    assert _count() == 0


def test_a_failed_vector_cleanup_is_recorded_and_can_run_again(
    store: PostgreSQLStore, doc_id: str, owner_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Qdrant is down during the last retry: an admin sees the row and runs the task again."""
    assert "handle_task_failure" in vars(failures)  # the import connects the failure handler
    index.index_document(doc_id)
    silent = PostgreSQLStore()  # no listener, as if the event waits in the queue
    silent.delete_document(doc_id)
    silent.close()
    tenant = f"index-{uuid.uuid4().hex[:12]}"
    tenant_sql(owner_url, tenant, "INSERT INTO tenants (id, name) VALUES (:t, :t)", t=tenant)
    try:
        good = index._make_vectors()
        down = QdrantStore(Settings())
        monkeypatch.setattr(down, "delete_document", _qdrant_down)
        monkeypatch.setattr(index, "_vectors", down)
        task_id = uuid.uuid4().hex
        request = {"id": task_id, "retries": index.MAX_RETRIES, "tenant_id": tenant}
        trace_task(index.index_document, task_id, (doc_id,), {}, request=request, app=app)
        assert _count() >= 3

        monkeypatch.setattr(index, "_vectors", good)
        with tenant_context(tenant):
            failed = store.failed_task_store()
            (row,) = failed.list_failed()
            assert (row.task_name, row.args) == ("index_document", {"document_id": doc_id})
            assert row.reason_code == "retries_exhausted"
            assert failed.mark_requeued(row.id) is not None
        assert index.index_document(**row.args) == "removed"
        assert _count() == 0
    finally:
        tenant_sql(owner_url, tenant, "DELETE FROM failed_tasks WHERE tenant_id = :t", t=tenant)
        tenant_sql(owner_url, tenant, "DELETE FROM tenants WHERE id = :t", t=tenant)


def _qdrant_down(*_: object, **__: object) -> None:
    raise VectorStoreError("delete_document")

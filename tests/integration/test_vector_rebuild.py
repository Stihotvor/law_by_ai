"""Rebuild for another model with real PostgreSQL and Qdrant: the switch and the tenant rule."""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterator
from dataclasses import astuple
from typing import Any

import pytest
from factories.vectors import drop_vectors
from fakes.embeddings import FakeEmbeddings, embedding_server
from qdrant_client.models import Distance, VectorParams

from config.settings import Settings, get_settings
from core.embeddings import EmbeddingClient, VectorSpace
from core.security import tenant_context
from plugins.relational_db.postgres import PostgreSQLStore
from storage.qdrant import QdrantStore, VectorStoreError
from tasks import fetch, index, rebuild
from tasks.celery_app import app

pytestmark = pytest.mark.integration

SIZE = 64
FIRST_PREFIX = "first: "
NEW = VectorSpace("other-model", SIZE, "text: ")  # the same size: only the model tells them apart
TEXT = "Rodzic składa wniosek o świadczenie na dziecko."
Save = Callable[[str, str | None], str]


@pytest.fixture
def server(postgres_url: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeEmbeddings]:
    alias = f"it_{uuid.uuid4().hex}"
    with embedding_server(SIZE) as state:
        monkeypatch.setenv("QDRANT_COLLECTION", alias)
        monkeypatch.setenv("QDRANT_VECTOR_SIZE", str(SIZE))
        monkeypatch.setenv("EMBEDDING_MODEL", "first-model")
        monkeypatch.setenv("EMBEDDING_DOCUMENT_PREFIX", FIRST_PREFIX)
        monkeypatch.setenv("EMBEDDING_BASE_URL", state.base_url)
        get_settings.cache_clear()
        fetch._close_store()
        index._close_clients()
        try:
            yield state
        finally:
            index._close_clients()
            fetch._close_store()
            with QdrantStore(Settings()) as store:
                drop_vectors(store._client, alias)
            monkeypatch.undo()
            get_settings.cache_clear()


@pytest.fixture
def documents(server: FakeEmbeddings, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Limit the tasks to the documents of this test; the database can hold others."""
    ids: list[str] = []
    store = type(fetch._make_store().chunk_store())
    monkeypatch.setattr(
        store, "document_ids", lambda _, after="", limit=500: sorted(i for i in ids if i > after)
    )
    return ids


@pytest.fixture
def save(documents: list[str]) -> Iterator[Save]:
    store = PostgreSQLStore()
    store.initialize()
    saved: list[tuple[str, str | None]] = []

    def _save(text: str, tenant: str | None) -> str:
        document_id = f"rebuild-{uuid.uuid4().hex}"
        row = {
            "id": document_id,
            "title": "Ustawa",
            "content": text,
            "source": "test",
            "source_url": f"https://example.invalid/{document_id}",
        }
        store.save_document(row, tenant_id=tenant)
        documents.append(document_id)
        saved.append((document_id, tenant))
        return document_id

    yield _save
    for document_id, tenant in saved:
        store.delete_document(document_id, tenant_id=tenant)
    store.close()


@pytest.fixture
def queue(monkeypatch: pytest.MonkeyPatch) -> list[list[Any]]:
    """Hold the queued steps, so a test can act between two of them."""
    steps: list[list[Any]] = []
    monkeypatch.setattr(app, "send_task", lambda _name, args, **_: steps.append(args))
    return steps


def _step(queue: list[list[Any]]) -> str:
    return str(rebuild.rebuild_document_vectors(*queue.pop()))


def _run(queue: list[list[Any]]) -> None:
    rebuild.rebuild_document_vectors(NEW.model, NEW.size, NEW.document_prefix)
    while queue:
        _step(queue)


def _use_new_model(monkeypatch: pytest.MonkeyPatch) -> None:
    """The operator sets the new model and restarts the services."""
    monkeypatch.setenv("EMBEDDING_MODEL", NEW.model)
    monkeypatch.setenv("EMBEDDING_DOCUMENT_PREFIX", NEW.document_prefix)
    get_settings.cache_clear()
    index._close_clients()


def _found(tenant: str | None = None) -> set[str]:
    settings = Settings()
    with QdrantStore(settings) as vectors, EmbeddingClient(settings) as embedder:
        vector = embedder.embed_query(TEXT)
        hits = vectors.search(vector, limit=100, tenant_id=tenant)
    return {str(hit.payload["document_id"]) for hit in hits}


def test_the_old_model_answers_until_the_switch_and_the_new_one_after_it(
    save: Save, queue: list[list[Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    document_id = save(TEXT, None)
    index.index_document(document_id)
    assert rebuild.rebuild_document_vectors(NEW.model, NEW.size, NEW.document_prefix) == "building"
    assert _found() == {document_id}

    assert _step(queue) == "switched"
    # The old process must not compare its vectors with those of the new model.
    with pytest.raises(VectorStoreError):
        _found()

    _use_new_model(monkeypatch)
    assert _found() == {document_id}
    assert _step(queue) == "done"


def test_the_tenant_rule_holds_after_the_switch(
    save: Save, queue: list[list[Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    shared, first, second = save(TEXT, None), save(TEXT, "t-a"), save(TEXT, "t-b")
    for document_id in (shared, first, second):
        index.index_document(document_id)
    _run(queue)
    _use_new_model(monkeypatch)

    assert _found("t-a") == {shared, first}
    assert _found("t-b") == {shared, second}
    assert _found() == {shared}
    with tenant_context("t-a"):
        assert _found() == {shared, first}


def test_changes_during_the_rebuild_are_not_lost(
    save: Save, queue: list[list[Any]], documents: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    kept, deleted = save(TEXT, None), save(TEXT, None)
    rebuild.rebuild_document_vectors(NEW.model, NEW.size, NEW.document_prefix)
    added = save(TEXT, None)
    fetch._make_store().delete_document(deleted)
    documents.remove(deleted)
    while queue[-1][-1] is False:
        _step(queue)
    late = save(TEXT, None)  # after the switch, before the last pass
    assert _step(queue) == "done"

    _use_new_model(monkeypatch)
    assert _found() == {kept, added, late}


def test_a_second_start_embeds_nothing_and_the_way_back_neither(
    save: Save,
    server: FakeEmbeddings,
    queue: list[list[Any]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    document_id = save(TEXT, None)
    index.index_document(document_id)
    _run(queue)
    calls = len(server.batches)
    _run(queue)
    rebuild.rebuild_document_vectors("first-model", SIZE, FIRST_PREFIX)
    while queue:
        _step(queue)
    assert len(server.batches) == calls
    assert _found() == {document_id}


def test_an_update_from_a_real_collection_needs_one_rebuild_with_the_same_model(
    server: FakeEmbeddings, save: Save, queue: list[list[Any]]
) -> None:
    """An older version made a real collection with the name that is an alias now."""
    settings = Settings()
    same = VectorSpace.of(settings)
    document_id = save(TEXT, None)
    with QdrantStore(settings) as vectors:
        vectors._client.create_collection(
            settings.qdrant_collection,
            vectors_config=VectorParams(size=SIZE, distance=Distance.COSINE),
        )
        with pytest.raises(VectorStoreError, match="another embedding model"):
            vectors.ensure_collection()

        assert rebuild.rebuild_document_vectors(*astuple(same)) == "building"
        # The new vectors are complete, but the old collection stays until the next pass.
        assert vectors._live_collection() is None
        assert vectors._client.collection_exists(settings.qdrant_collection)
        while queue:
            _step(queue)
        assert vectors.is_live()
        vectors.ensure_collection()
    assert _found() == {document_id}
    assert len(server.batches) == 2  # one for the document, one for the query

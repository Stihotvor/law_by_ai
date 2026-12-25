"""The store of the UI tells the index task about each approved or deleted document."""

from __future__ import annotations

from tasks.celery_app import queue_document_index
from ui.components import auth


def test_store_queues_the_index_after_an_approval_and_a_delete() -> None:
    auth._store.clear()
    store = auth._store()
    try:
        assert store._on_document_approved == (queue_document_index,)
        assert store._on_document_deleted == (queue_document_index,)
    finally:
        auth._store.clear()

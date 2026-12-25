"""The store of the pages: its version repository and its index listeners."""

from __future__ import annotations

from pathlib import Path

import pytest

from storage.git_versions import GitVersionRepository
from tasks.celery_app import queue_document_index
from ui.components import auth


def test_store_reads_versions_from_the_settings_path(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("DOCUMENT_VERSIONS_PATH", str(tmp_path))
    auth._store.clear()
    try:
        repository = auth.get_store()._version_repository
    finally:
        auth._store.clear()
    assert isinstance(repository, GitVersionRepository)
    assert repository._path == tmp_path


def test_store_queues_the_index_after_an_approval_and_a_delete() -> None:
    auth._store.clear()
    store = auth._store()
    try:
        assert store._on_document_approved == (queue_document_index,)
        assert store._on_document_deleted == (queue_document_index,)
    finally:
        auth._store.clear()

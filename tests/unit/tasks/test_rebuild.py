"""Celery task ``rebuild_document_vectors`` with fake stores: the steps and the switch."""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import pytest

from agents.document_indexer import IndexResult
from core.embeddings import VectorSpace
from tasks import celery_app, rebuild
from tasks.index import MAX_RETRIES, RETRIED_ERRORS

START: list[Any] = ["model-b", 8, "text: "]


class Rig:
    """Two documents, a rebuild target and the queue."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.ids = ["a", "b"]
        self.pending = {"a", "b"}
        self.copied: list[str] = []
        self.sent: list[list[Any]] = []
        self.clock = 0.0
        documents = MagicMock()
        documents.document_ids.side_effect = lambda after, limit: [i for i in self.ids if i > after]
        documents.missing.side_effect = lambda page: [i for i in page if i not in self.ids]
        store = MagicMock()
        store.chunk_store.return_value = documents
        monkeypatch.setattr(rebuild.fetch, "_make_store", lambda: store)
        self.qdrant, self.embedding = MagicMock(), MagicMock()
        self.vectors = self.qdrant.return_value.__enter__.return_value
        self.vectors.document_id_pages.return_value = [["a", "b"]]
        monkeypatch.setattr(rebuild, "QdrantStore", self.qdrant)
        monkeypatch.setattr(rebuild, "EmbeddingClient", self.embedding)
        monkeypatch.setattr(rebuild, "DocumentIndexer", lambda *_: self)
        monkeypatch.setattr(rebuild.time, "monotonic", lambda: self.clock)
        monkeypatch.setattr(celery_app.app, "send_task", self._send)

    def copy(self, document_id: str) -> IndexResult:
        self.copied.append(document_id)
        if document_id in self.pending:
            self.pending.remove(document_id)
            return IndexResult.INDEXED
        return IndexResult.SYNCED if document_id in self.ids else IndexResult.REMOVED

    def _send(self, name: str, *, args: list[Any], retry: bool, ignore_result: bool) -> None:
        assert (name, retry, ignore_result) == ("rebuild_document_vectors", False, True)
        self.sent.append(args)

    def step(self) -> str:
        """Run the queued step."""
        return str(rebuild.rebuild_document_vectors(*self.sent.pop()))


@pytest.fixture
def rig(monkeypatch: pytest.MonkeyPatch) -> Rig:
    rig = Rig(monkeypatch)
    rig.sent.append(START)
    return rig


def test_the_alias_moves_after_a_pass_without_changes(rig: Rig) -> None:
    assert rig.step() == "building"
    rig.vectors.make_live.assert_not_called()
    assert rig.sent == [["model-b", 8, "text: ", "", 0, False]]

    assert rig.step() == "switched"
    rig.vectors.make_live.assert_called_once_with()
    assert rig.sent == [["model-b", 8, "text: ", "", 0, True]]

    rig.pending = {"a"}  # changed around the switch
    assert rig.step() == "done"
    assert rig.sent == []
    assert rig.copied == ["a", "b"] * 3
    rig.vectors.make_live.assert_called_once_with()


def test_the_clients_are_for_the_new_model(rig: Rig) -> None:
    rig.step()
    space = VectorSpace("model-b", 8, "text: ")
    rig.qdrant.assert_called_once_with(rebuild_for=space)
    rig.embedding.assert_called_once_with(space=space)
    rig.vectors.ensure_collection.assert_called_once_with()


def test_a_step_ends_after_its_time_and_the_next_one_goes_on(rig: Rig) -> None:
    rig.clock = 1.0

    def slow(document_id: str) -> IndexResult:
        rig.clock += rebuild.STEP_SECONDS
        return Rig.copy(rig, document_id)

    rig.__dict__["copy"] = slow
    assert rig.step() == "building"
    assert rig.copied == ["a"]
    assert rig.sent == [["model-b", 8, "text: ", "a", 1, False]]
    rig.step()
    assert rig.copied == ["a", "b"]
    assert rig.sent == [["model-b", 8, "text: ", "b", 2, False]]
    # The end of the pass still knows that documents changed.
    assert rig.step() == "building"
    rig.vectors.make_live.assert_not_called()


def test_points_of_a_deleted_document_are_removed(rig: Rig) -> None:
    rig.vectors.document_id_pages.return_value = [["a", "gone"]]
    rig.step()
    assert rig.copied == ["a", "b", "gone"]


@pytest.mark.parametrize(
    ("model", "size", "prefix"),
    [
        ("", 8, ""),
        (" ", 8, ""),
        (None, 8, ""),
        ("m", 0, ""),
        ("m", 65536, ""),
        ("m", "8", ""),
        ("m", True, ""),
        ("m", 8, None),
    ],
)
def test_bad_arguments_are_refused_before_any_work(
    rig: Rig, model: Any, size: Any, prefix: Any
) -> None:
    with pytest.raises(ValueError, match=r"model|vector_size|document_prefix"):
        rebuild.rebuild_document_vectors(model, size, prefix)
    rig.qdrant.assert_not_called()


def test_the_task_is_registered_and_retries_like_the_index_task() -> None:
    task: Any = rebuild.rebuild_document_vectors
    assert "tasks.rebuild" in celery_app.app.conf.include
    assert task.autoretry_for == RETRIED_ERRORS
    assert task.max_retries == MAX_RETRIES

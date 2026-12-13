"""PostgreSQLStore.answer_store() builds the answer store on the store engine."""

from __future__ import annotations

import pytest

from plugins.relational_db.postgres import PostgreSQLStore, SchemaNotAtHeadError


def test_initialization_error_passes_through(monkeypatch: pytest.MonkeyPatch) -> None:
    store = PostgreSQLStore()

    def boom() -> None:
        raise SchemaNotAtHeadError("a", "b")

    monkeypatch.setattr(store, "initialize", boom)
    with pytest.raises(SchemaNotAtHeadError):
        store.answer_store()


def test_uninitialized_engine_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    store = PostgreSQLStore()
    monkeypatch.setattr(store, "initialize", lambda: None)
    assert store._engine is None
    with pytest.raises(RuntimeError, match="not initialized"):
        store.answer_store()

"""PostgreSQLStore.procedure_repository() builds the procedure adapter on the store engine."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from plugins.relational_db import postgres
from plugins.relational_db.postgres import PostgreSQLStore, SchemaNotAtHeadError
from plugins.relational_db.procedures import PostgresProcedureRepository


def _fake_initialize(store: PostgreSQLStore, engine: MagicMock) -> None:
    store._engine = engine
    store._initialized = True


def test_factory_initializes_the_store(monkeypatch: pytest.MonkeyPatch) -> None:
    store = PostgreSQLStore()
    calls: list[int] = []

    def init() -> None:
        calls.append(1)
        _fake_initialize(store, MagicMock())

    monkeypatch.setattr(store, "initialize", init)
    store.procedure_repository()
    assert calls == [1]


def test_factory_returns_adapter_on_store_engine() -> None:
    store = PostgreSQLStore()
    engine = MagicMock()
    _fake_initialize(store, engine)
    repo = store.procedure_repository()
    assert isinstance(repo, PostgresProcedureRepository)
    assert repo._engine is engine


def test_rebuild_after_close_uses_new_engine(monkeypatch: pytest.MonkeyPatch) -> None:
    store = PostgreSQLStore()
    first_engine, second_engine = MagicMock(), MagicMock()
    _fake_initialize(store, first_engine)
    first = store.procedure_repository()
    store.close()
    monkeypatch.setattr(store, "initialize", lambda: _fake_initialize(store, second_engine))
    second = store.procedure_repository()
    assert isinstance(first, PostgresProcedureRepository)
    assert isinstance(second, PostgresProcedureRepository)
    assert second._engine is second_engine
    assert second is not first
    assert first._engine is first_engine


def test_initialization_error_passes_through(monkeypatch: pytest.MonkeyPatch) -> None:
    store = PostgreSQLStore()

    def boom() -> None:
        raise SchemaNotAtHeadError("a", "b")

    monkeypatch.setattr(store, "initialize", boom)
    with pytest.raises(SchemaNotAtHeadError):
        store.procedure_repository()


def test_uninitialized_engine_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    store = PostgreSQLStore()
    monkeypatch.setattr(store, "initialize", lambda: None)
    assert store._engine is None
    with pytest.raises(RuntimeError, match="not initialized"):
        store.procedure_repository()


def test_module_imports_adapter() -> None:
    assert postgres.PostgresProcedureRepository is PostgresProcedureRepository

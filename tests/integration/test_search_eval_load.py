"""The search eval loads a corpus and measures the real search. Only the model is fake."""

from __future__ import annotations

import importlib.util
import sys
import uuid
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType

import pytest
from factories.vectors import drop_vectors
from fakes.embeddings import FakeEmbeddings, embedding_server
from sqlalchemy import create_engine, text

from agents.document_indexer import DocumentIndexer
from config.settings import Settings, get_settings
from core.embeddings import EmbeddingClient
from core.search.hybrid import HybridSearch
from evals.search_corpus import Query, Source
from plugins.relational_db.postgres import PostgreSQLStore
from storage.qdrant import QdrantStore

pytestmark = pytest.mark.integration

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "eval_search.py"
SIZE = 256
# A word no other test document has, so the shared database cannot disturb the results.
MARK = "ewaluacjonista"
TEXTS = {
    "DU/1900/1": f"{MARK} Alimenty na dziecko ustala sąd rodzinny na wniosek rodzica.",
    "DU/1900/2": f"{MARK} Podatek dochodowy rozlicza się w zeznaniu rocznym do końca kwietnia.",
}


def _script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("eval_search", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def server(postgres_url: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeEmbeddings]:
    with embedding_server(SIZE) as state:
        monkeypatch.setenv("QDRANT_COLLECTION", f"it_{uuid.uuid4().hex}")
        monkeypatch.setenv("QDRANT_VECTOR_SIZE", str(SIZE))
        monkeypatch.setenv("EMBEDDING_BASE_URL", state.base_url)
        yield state


def test_a_loaded_corpus_can_be_measured(server: FakeEmbeddings) -> None:
    ev = _script()
    run = uuid.uuid4().hex
    sources = [Source(act, "Ustawa", "test", f"https://example.org/{run}/{act}") for act in TEXTS]
    queries = [
        Query("pl-maintenance", "pl", f"{MARK} alimenty na dzieci", frozenset({"DU/1900/1"})),
        Query("en-tax", "en", f"{MARK} podatki dochodowe", frozenset({"DU/1900/2"})),
        Query("uk-tax", "uk", f"{MARK} zeznanie roczne", frozenset({"DU/1900/2"})),
    ]
    store = PostgreSQLStore()
    store.initialize()
    try:
        with EmbeddingClient(Settings()) as embedder, QdrantStore(Settings()) as vectors:
            vectors.ensure_collection()
            try:
                indexer = DocumentIndexer(store.chunk_store(), embedder, vectors)
                ev.load(store, indexer, sources, TEXTS)
                embedded = len(server.texts)
                assert embedded >= len(TEXTS)
                ev.load(store, indexer, sources, TEXTS)
                assert len(server.texts) == embedded  # a second run embeds nothing
                search = HybridSearch(
                    store.search_reader(), embedder, vectors, 0.3, foreign_min_similarity=0.72
                )
                found = ev.measure(
                    lambda query: search.search(query, limit=1),
                    queries,
                    {source.url: source.act for source in sources},
                )
            finally:
                drop_vectors(vectors._client, vectors._collection)
    finally:
        store.close()
        engine = create_engine(get_settings().postgres_owner_url)
        with engine.begin() as conn:
            conn.execute(
                text("DELETE FROM legal_document WHERE source_url LIKE :prefix"),
                {"prefix": f"https://example.org/{run}/%"},
            )
        engine.dispose()
    assert found.recall == {"pl": 1.0, "en": 1.0, "uk": 1.0}
    assert found.p95_s > 0

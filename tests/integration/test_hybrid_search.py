"""Hybrid search with a real PostgreSQL and a real Qdrant. Only the embedding model is fake.

The fake model compares word stems, so these tests check the wiring and the rules, not the
search quality of a real model.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterator

import pytest
from factories.scratch_db import tenant_sql
from factories.vectors import drop_vectors
from fakes.embeddings import FakeEmbeddings, embedding_server
from sqlalchemy import create_engine, text

from agents.document_indexer import DocumentIndexer
from config.settings import Settings, get_settings
from core.citations import Answer, NoReliableAnswer
from core.content_hash import text_digest
from core.documents import DocumentFilters
from core.embeddings import EmbeddingClient
from core.search.cited_answers import CitedAnswerService
from core.search.errors import SearchUnavailableError
from core.search.hybrid import HybridSearch, SearchResult
from core.search.similar import similar_documents
from core.security import ADMIN, RequestPrincipal, principal_context, tenant_context
from plugins.relational_db.postgres import PostgreSQLStore
from storage.qdrant import QdrantStore

pytestmark = pytest.mark.integration

SIZE = 256
ADMIN_USER = RequestPrincipal(email="admin@example.invalid", role=ADMIN)
# A word no other test document has, so the shared database cannot disturb the results.
MARK = "kwadratura"

TEXTS = {
    "alimony": f"{MARK} Alimenty na dziecko ustala sąd rodzinny na wniosek rodzica.",
    "tax": f"{MARK} Podatek dochodowy rozlicza się w zeznaniu rocznym do końca kwietnia.",
    "leave": f"{MARK} Urlop rodzicielski przysługuje obojgu rodzicom dziecka.",
    "permit": f"{MARK} Karta pobytu jest wydawana przez wojewodę cudzoziemcom.",
}

Save = Callable[..., str]


@pytest.fixture
def server(postgres_url: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeEmbeddings]:
    name = f"it_{uuid.uuid4().hex}"
    with embedding_server(SIZE) as state:
        monkeypatch.setenv("QDRANT_COLLECTION", name)
        monkeypatch.setenv("QDRANT_VECTOR_SIZE", str(SIZE))
        monkeypatch.setenv("EMBEDDING_BASE_URL", state.base_url)
        yield state


@pytest.fixture
def store(server: FakeEmbeddings) -> Iterator[PostgreSQLStore]:
    s = PostgreSQLStore()
    s.initialize()
    yield s
    s.close()


@pytest.fixture
def vectors(server: FakeEmbeddings) -> Iterator[QdrantStore]:
    with QdrantStore(Settings()) as v:
        v.ensure_collection()
        yield v
        drop_vectors(v._client, v._collection)


@pytest.fixture
def embedder(server: FakeEmbeddings) -> Iterator[EmbeddingClient]:
    with EmbeddingClient(Settings()) as client:
        yield client


@pytest.fixture
def save(store: PostgreSQLStore, vectors: QdrantStore, embedder: EmbeddingClient) -> Iterator[Save]:
    """Store, approve and index one document; all are removed afterwards."""
    ids: list[str] = []
    indexer = DocumentIndexer(store.chunk_store(), embedder, vectors)

    def run(
        name: str,
        content: str,
        *,
        tenant: str | None = None,
        area: str | None = None,
        approve: bool = True,
        doc_type: str | None = None,
    ) -> str:
        document_id = f"{name}-{uuid.uuid4().hex}"
        ids.append(document_id)
        store.save_document(
            {
                "id": document_id,
                "title": f"Dokument {name}",
                "content": content,
                "source": "test",
                "source_url": f"https://example.org/{document_id}",
                "doc_type": doc_type,
            },
            tenant_id=tenant,
        )
        if approve:
            with principal_context(ADMIN_USER):
                store.approve(document_id, area, expected_hash=text_digest(content))
        indexer.index(document_id)
        return document_id

    yield run
    engine = create_engine(get_settings().postgres_owner_url)
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM legal_document WHERE id = ANY(:ids)"), {"ids": ids})
        conn.execute(
            text("DELETE FROM rejected_document WHERE document_id = ANY(:ids)"), {"ids": ids}
        )
    engine.dispose()


@pytest.fixture
def search(store: PostgreSQLStore, vectors: QdrantStore, embedder: EmbeddingClient) -> HybridSearch:
    return HybridSearch(
        store.search_reader(), embedder, vectors, min_similarity=0.3, foreign_min_similarity=0.72
    )


def _names(result: SearchResult) -> list[str]:
    return [hit.document.document_id.split("-")[0] for hit in result.hits]


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        (f"{MARK} alimenty na dzieci", "alimony"),
        (f"{MARK} podatki dochodowe", "tax"),
        (f"{MARK} urlop dla rodziców", "leave"),
        (f"{MARK} karta pobytu cudzoziemca", "permit"),
    ],
)
def test_expected_document_is_in_the_top_three(
    save: Save, search: HybridSearch, query: str, expected: str
) -> None:
    for name, content in TEXTS.items():
        save(name, content)
    result = search.search(query)
    assert expected in _names(result)[:3]
    assert all(0.0 <= hit.score <= 1.0 for hit in result.hits)
    assert result.unavailable == frozenset()


def test_vector_search_finds_what_the_text_search_misses(
    save: Save, search: HybridSearch, store: PostgreSQLStore
) -> None:
    save("alimony", TEXTS["alimony"])
    query = f"{MARK} alimenty sąd rodzinny nieobecne"
    assert store.search_documents(query) == []
    assert _names(search.search(query)) == ["alimony"]


def test_a_document_in_review_and_a_rejected_one_are_hidden(
    save: Save, search: HybridSearch, store: PostgreSQLStore
) -> None:
    save("alimony", TEXTS["alimony"], approve=False)
    # The vectors of a rejected document stay until the cleanup task ran.
    rejected = save("leave", TEXTS["leave"])
    with principal_context(ADMIN_USER):
        store.reject(rejected)
    assert _names(search.search(f"{MARK} dziecko")) == []


def test_an_old_vector_status_does_not_show_a_document(
    save: Save, search: HybridSearch, vectors: QdrantStore
) -> None:
    hidden = save("alimony", TEXTS["alimony"], approve=False)
    vectors.set_document_facets(hidden, {"status": "approved"})
    assert _names(search.search(f"{MARK} alimenty")) == []


def test_filters_limit_both_sources(save: Save, search: HybridSearch) -> None:
    save("alimony", TEXTS["alimony"], area="family", doc_type="Ustawa")
    save("tax", TEXTS["tax"], area="taxes", doc_type="Kodeks")
    assert set(_names(search.search(MARK))) == {"alimony", "tax"}
    assert _names(search.search(MARK, filters=DocumentFilters(area="taxes"))) == ["tax"]
    assert _names(search.search(MARK, filters=DocumentFilters(doc_type="Ustawa"))) == ["alimony"]
    assert _names(search.search(MARK, filters=DocumentFilters(area="child_care"))) == []


def test_a_tenant_sees_its_own_and_shared_documents_only(save: Save, search: HybridSearch) -> None:
    save("alimony", TEXTS["alimony"], tenant="tenant-a")
    save("tax", TEXTS["tax"], tenant="tenant-b")
    save("leave", TEXTS["leave"])
    with tenant_context("tenant-a"):
        assert set(_names(search.search(MARK))) == {"alimony", "leave"}
    with tenant_context("tenant-b"):
        assert set(_names(search.search(MARK))) == {"tax", "leave"}
    assert _names(search.search(MARK)) == ["leave"]


def test_no_quote_leaves_the_tenant_of_its_document(save: Save, store: PostgreSQLStore) -> None:
    """``chunk`` has no row level security, so the reader must filter every read."""
    document_id = save("alimony", TEXTS["alimony"], tenant="tenant-a")
    reader = store.search_reader()
    asked = ({document_id: 0}, {document_id: None}, {document_id: 999})
    for tenant in ("tenant-b", None):
        with tenant_context(tenant):
            assert [reader.quotes(positions, "alimenty") for positions in asked] == [{}, {}, {}]
    with tenant_context("tenant-a"):
        assert all(reader.quotes(positions, "alimenty") for positions in asked)


def test_an_area_from_the_approval_is_found_by_the_filter(
    store: PostgreSQLStore, save: Save, search: HybridSearch
) -> None:
    document_id = save("alimony", TEXTS["alimony"], approve=False)
    with principal_context(ADMIN_USER):
        store.approve(document_id, "family", expected_hash=text_digest(TEXTS["alimony"]))
    # The vectors still hold no area until the queued run ends; the text search finds it.
    found = search.search(f"{MARK} alimenty", filters=DocumentFilters(area="family"))
    assert [(hit.document.document_id, hit.document.area) for hit in found.hits] == [
        (document_id, "family")
    ]


def test_the_quote_is_the_chunk_that_fits(save: Save, search: HybridSearch) -> None:
    filler = "Przepis ogólny bez znaczenia dla sprawy. " * 60
    save("long", f"{filler}\n\n{TEXTS['alimony']}\n\n{filler}")
    (hit,) = search.search(f"{MARK} alimenty").hits
    assert "Alimenty na dziecko" in hit.quote


def test_a_document_without_chunks_is_found_by_text(
    store: PostgreSQLStore, save: Save, search: HybridSearch
) -> None:
    document_id = save("alimony", TEXTS["alimony"])
    store.chunk_store().replace(document_id, [])
    search._vectors.delete_document(document_id)  # type: ignore[attr-defined]
    (hit,) = search.search(f"{MARK} alimenty").hits
    assert hit.quote == TEXTS["alimony"]


def test_model_down_uses_the_text_search(
    save: Save, search: HybridSearch, server: FakeEmbeddings
) -> None:
    save("alimony", TEXTS["alimony"])
    server.status = 503
    result = search.search(f"{MARK} alimenty")
    assert _names(result) == ["alimony"]
    assert result.unavailable == {"vector"}


def _owner_sql(sql: str, tenant: str, **params: object) -> None:
    tenant_sql(get_settings().postgres_owner_url, tenant, sql, **params)


@pytest.fixture
def user(postgres_url: str) -> Iterator[tuple[str, str]]:
    """A tenant with one user; the answers go away with them."""
    tenant, user_id = f"t-{uuid.uuid4().hex[:10]}", f"u-{uuid.uuid4().hex[:10]}"
    _owner_sql("INSERT INTO tenants (id, name) VALUES (:t, 'search test')", tenant, t=tenant)
    _owner_sql(
        "INSERT INTO users (id, tenant_id, email, password_hash, role, name, is_active) "
        "VALUES (:u, :t, :e, 'h', 'user', '', true)",
        tenant,
        u=user_id,
        t=tenant,
        e=f"{user_id}@example.invalid",
    )
    yield tenant, user_id
    for sql in (
        "DELETE FROM answer WHERE tenant_id = :t",
        "DELETE FROM users WHERE tenant_id = :t",
        "DELETE FROM tenants WHERE id = :t",
    ):
        _owner_sql(sql, tenant, t=tenant)


def test_a_cited_answer_is_saved_and_read_for_its_tenant_only(
    save: Save, search: HybridSearch, store: PostgreSQLStore, user: tuple[str, str]
) -> None:
    tenant, user_id = user
    document_id = save("alimony", TEXTS["alimony"], tenant=tenant)
    answers = store.answer_store()
    service = CitedAnswerService(search, answers, min_confidence=0.5)
    with tenant_context(tenant):
        saved = service.answer(user_id, f"{MARK} alimenty na dziecko")
        refusal = service.answer(user_id, f"{MARK} paszport kolejka lotnisko granica celna")
        found = answers.get(saved.id, user_id)
    assert found is not None
    assert isinstance(found.result, Answer)
    (citation,) = found.result.citations
    assert citation.document_id == document_id
    assert citation.quote == TEXTS["alimony"]
    assert citation.source_url == f"https://example.org/{document_id}"
    assert 0.5 <= citation.confidence <= 1.0
    assert isinstance(refusal.result, NoReliableAnswer)
    with tenant_context("another-tenant"):
        assert answers.get(saved.id, user_id) is None
        assert isinstance(service.evaluate(f"{MARK} alimenty").result, NoReliableAnswer)


def test_postgresql_down_is_a_clear_error(
    store: PostgreSQLStore, save: Save, vectors: QdrantStore, embedder: EmbeddingClient
) -> None:
    save("alimony", TEXTS["alimony"])
    reader = store.search_reader()
    engine = create_engine("postgresql+psycopg://nobody:x@127.0.0.1:1/none")
    reader._engine = engine
    with pytest.raises(SearchUnavailableError):
        HybridSearch(reader, embedder, vectors, 0.3, foreign_min_similarity=0.72).search(
            f"{MARK} alimenty"
        )


def test_similar_documents_never_cross_tenants(
    save: Save, store: PostgreSQLStore, vectors: QdrantStore
) -> None:
    own = save("own", "Urlop rodzicielski przysługuje rodzicom dziecka.", tenant="a")
    shared = save("shared", "Urlop rodzicielski trwa do 41 tygodni.", tenant=None)
    foreign = save("foreign", "Urlop rodzicielski przysługuje rodzicom dziecka.", tenant="b")
    pending = save("pending", "Urlop rodzicielski dla rodziców.", tenant="a", approve=False)
    with tenant_context("a"):
        found = similar_documents(own, vectors, store.search_reader())
        assert [d.document_id for d in found] == [shared]
        assert vectors.similar(foreign, limit=20, facets={}) == []
        raw = {m.document_id for m in vectors.similar(own, limit=20, facets={})}
    assert foreign not in raw
    assert pending not in {d.document_id for d in found}


def test_a_document_back_in_review_is_not_listed_as_similar(
    save: Save, store: PostgreSQLStore, vectors: QdrantStore
) -> None:
    own = save("own", "Urlop rodzicielski przysługuje rodzicom dziecka.")
    stale = save("stale", "Urlop rodzicielski trwa do 41 tygodni.")
    assert [d.document_id for d in similar_documents(own, vectors, store.search_reader())] == [
        stale
    ]
    # A new text goes back to review; the vectors still say "approved" until a re-index.
    _owner_sql("UPDATE legal_document SET status = 'needs_review' WHERE id = :id", "", id=stale)
    assert stale in {m.document_id for m in vectors.similar(own, limit=20, facets={})}
    assert similar_documents(own, vectors, store.search_reader()) == ()

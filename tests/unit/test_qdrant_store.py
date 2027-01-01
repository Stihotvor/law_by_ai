"""QdrantStore with a fake client at the network edge (qdrant-store T2)."""

import hashlib
import threading
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from qdrant_client.http.exceptions import UnexpectedResponse
from qdrant_client.models import (
    DeleteAliasOperation,
    Distance,
    FieldCondition,
    Filter,
    MatchAny,
    Range,
    VectorParams,
)

import storage.qdrant as q
from core.embeddings import VectorSpace
from core.search.hybrid import VectorMatch
from core.security.principal import PrincipalRequiredError
from core.security.tenant import reset_current_tenant, tenant_context
from storage.qdrant import (
    SHARED,
    SHARED_VALUE,
    QdrantStore,
    VectorPoint,
    VectorStoreError,
    _filter,
    _resolve_read_tenant,
)

SIZE = 3
FAKE_API_KEY = "fake-key-123"
MODEL = "model-a"
PREFIX = "text: "
MODEL_HASH = hashlib.sha256(f"{MODEL}\0{PREFIX}".encode()).hexdigest()[:12]
VECTOR = f"model-{MODEL_HASH}"
OWN = f"col--{MODEL_HASH}-{SIZE}"


def _resp(code: int) -> UnexpectedResponse:
    return UnexpectedResponse(code, "x", b"", httpx.Headers())


class FakeClient:
    def __init__(self, **kwargs: Any) -> None:
        self.kwargs = kwargs
        self.calls: list[tuple[str, tuple[Any, ...], dict[str, Any]]] = []
        self.fail: Exception | None = None
        self.create_error: Exception | None = None
        self.params: Any = {VECTOR: VectorParams(size=SIZE, distance=Distance.COSINE)}
        self.collections: set[str] = set()
        self.aliases: dict[str, str] = {}
        self.count_value = 7
        self.points: list[Any] = []
        self.groups: list[Any] = []
        self.pages: list[tuple[list[Any], Any]] = []
        self.lock = threading.Lock()
        self.created = False

    def _rec(self, name: str, *a: Any, **kw: Any) -> None:
        with self.lock:
            self.calls.append((name, a, kw))
        if self.fail is not None:
            raise self.fail

    def create_collection(self, *a: Any, **kw: Any) -> None:
        self._rec("create_collection", *a, **kw)
        with self.lock:
            if self.create_error is not None:
                raise self.create_error
            if self.created:
                raise _resp(409)
            self.created = True
            self.collections.add(a[0])

    def collection_exists(self, name: str) -> bool:
        self._rec("collection_exists", name)
        return name in self.collections or name in self.aliases

    def delete_collection(self, name: str) -> None:
        self._rec("delete_collection", name)
        self.collections.remove(name)

    def get_aliases(self) -> Any:
        self._rec("get_aliases")
        found = [SimpleNamespace(alias_name=a, collection_name=c) for a, c in self.aliases.items()]
        return SimpleNamespace(aliases=found)

    def update_collection_aliases(self, steps: list[Any]) -> None:
        self._rec("update_collection_aliases", steps)
        for step in steps:
            if isinstance(step, DeleteAliasOperation):
                del self.aliases[step.delete_alias.alias_name]
            else:
                alias = step.create_alias.alias_name
                assert alias not in self.collections
                self.aliases[alias] = step.create_alias.collection_name

    def get_collection(self, *a: Any, **kw: Any) -> Any:
        self._rec("get_collection", *a, **kw)
        return SimpleNamespace(config=SimpleNamespace(params=SimpleNamespace(vectors=self.params)))

    def create_payload_index(self, *a: Any, **kw: Any) -> None:
        self._rec("create_payload_index", *a, **kw)

    def upsert(self, *a: Any, **kw: Any) -> None:
        self._rec("upsert", *a, **kw)

    def delete(self, *a: Any, **kw: Any) -> None:
        self._rec("delete", *a, **kw)

    def set_payload(self, *a: Any, **kw: Any) -> None:
        self._rec("set_payload", *a, **kw)

    def delete_payload(self, *a: Any, **kw: Any) -> None:
        self._rec("delete_payload", *a, **kw)

    def scroll(self, *a: Any, **kw: Any) -> Any:
        self._rec("scroll", *a, **kw)
        return self.pages.pop(0)

    def query_points(self, *a: Any, **kw: Any) -> Any:
        self._rec("query_points", *a, **kw)
        return SimpleNamespace(points=self.points)

    def query_points_groups(self, *a: Any, **kw: Any) -> Any:
        self._rec("query_points_groups", *a, **kw)
        return SimpleNamespace(groups=self.groups)

    def count(self, *a: Any, **kw: Any) -> Any:
        self._rec("count", *a, **kw)
        return SimpleNamespace(count=self.count_value)

    def close(self) -> None:
        pass

    def names(self) -> list[str]:
        return [c[0] for c in self.calls]


def _settings(
    url: str = "http://localhost:6333", key: str = "", allow_http_key: bool = False
) -> Any:
    return SimpleNamespace(
        qdrant_url=url,
        qdrant_api_key=key,
        qdrant_allow_http_key=allow_http_key,
        qdrant_collection="col",
        qdrant_vector_size=SIZE,
        embedding_model=MODEL,
        embedding_document_prefix=PREFIX,
        qdrant_timeout=10.0,
    )


@pytest.fixture(autouse=True)
def _no_tenant() -> Any:
    reset_current_tenant()
    yield
    reset_current_tenant()


@pytest.fixture
def store(monkeypatch: pytest.MonkeyPatch) -> QdrantStore:
    monkeypatch.setattr(q, "QdrantClient", FakeClient)
    return QdrantStore(_settings())


def fake(store: QdrantStore) -> FakeClient:
    return store._client  # type: ignore[return-value]


def _point(chunk_id: str = "c1", **payload: Any) -> VectorPoint:
    return VectorPoint(chunk_id, [0.1, 0.2, 0.3], payload)


def _tenant_filter(*values: str) -> Filter:
    return Filter(must=[FieldCondition(key="tenant", match=MatchAny(any=list(values)))])


V = [0.1, 0.2, 0.3]


def test_tenant_read_filter(store: QdrantStore) -> None:
    store.search(V, tenant_id="A")
    flt = fake(store).calls[-1][2]["query_filter"]
    assert flt == _tenant_filter("A", SHARED_VALUE)
    assert _resolve_read_tenant("A") == "A"


def test_argument_beats_context(store: QdrantStore) -> None:
    with tenant_context("B"):
        store.search(V, tenant_id="A")
    assert fake(store).calls[-1][2]["query_filter"] == _tenant_filter("A", SHARED_VALUE)


def test_context_used_without_argument(store: QdrantStore) -> None:
    with tenant_context("B"):
        store.count()
    assert fake(store).calls[-1][2]["count_filter"] == _tenant_filter("B", SHARED_VALUE)


def test_no_tenant_reads_shared_only(store: QdrantStore) -> None:
    store.search(V)
    store.count()
    c = fake(store).calls
    assert c[0][2]["query_filter"] == _tenant_filter(SHARED_VALUE)
    assert c[1][2]["count_filter"] == _tenant_filter(SHARED_VALUE)
    assert _resolve_read_tenant(None) is None
    assert _filter(None, None) == _tenant_filter(SHARED_VALUE)


def test_read_rejects_shared_literal_and_bad_id(store: QdrantStore) -> None:
    for bad in (SHARED_VALUE, "a b", ""):
        with pytest.raises(ValueError, match="tenant_id must match"):
            store.search(V, tenant_id=bad)
    assert fake(store).calls == []


def test_write_without_tenant(store: QdrantStore) -> None:
    with pytest.raises(PrincipalRequiredError):
        store.upsert([_point()])
    assert fake(store).calls == []


def test_write_uses_context_tenant(store: QdrantStore) -> None:
    with tenant_context("B"):
        assert store.upsert([_point()]) == 1
    call = fake(store).calls[0]
    assert call[2]["wait"] is True
    assert call[2]["points"][0].payload["tenant"] == "B"


def test_shared_write(store: QdrantStore) -> None:
    store.upsert([_point(area="tax")], tenant_id=SHARED)
    payload = fake(store).calls[0][2]["points"][0].payload
    assert payload == {"area": "tax", "tenant": "*shared*", "chunk_id": "c1"}


def test_caller_cannot_set_tenant(store: QdrantStore) -> None:
    for key in ("tenant", "chunk_id"):
        with pytest.raises(ValueError, match="must not hold tenant or chunk_id"):
            store.upsert([VectorPoint("c1", V, {key: "x"})], tenant_id="A")
    assert fake(store).calls == []


@pytest.mark.parametrize("bad", ["", None, 5])
def test_chunk_id_must_be_non_empty_str(store: QdrantStore, bad: Any) -> None:
    with pytest.raises(ValueError, match="chunk_id must be a non-empty str"):
        store.upsert([VectorPoint(bad, V, {})], tenant_id="A")
    assert fake(store).calls == []


def test_facet_keys_in_payload(store: QdrantStore) -> None:
    for bad in ("", 5):
        with pytest.raises(ValueError, match="must be a non-empty str"):
            store.upsert([_point(area=bad)], tenant_id="A")
    assert fake(store).calls == []


def test_point_without_facet_keys_is_written(store: QdrantStore) -> None:
    assert store.upsert([_point()], tenant_id="A") == 1


def test_stable_id(store: QdrantStore) -> None:
    store.upsert([_point()], tenant_id="A")
    store.upsert([_point()], tenant_id="A")
    ids = [c[2]["points"][0].id for c in fake(store).calls]
    assert ids[0] == ids[1]


def test_id_mapping_is_fixed(store: QdrantStore) -> None:
    store.upsert([_point("chunk-1")], tenant_id="A")
    assert fake(store).calls[0][2]["points"][0].id == "beabf0a6-cb67-5a4e-95f2-c98d0143bef3"


def test_same_chunk_id_differs_per_tenant(store: QdrantStore) -> None:
    store.upsert([_point("dup")], tenant_id="A")
    store.upsert([_point("dup")], tenant_id="B")
    store.upsert([_point("dup")], tenant_id=SHARED)
    ids = [c[2]["points"][0].id for c in fake(store).calls]
    assert len(set(ids)) == 3


def test_same_tenant_and_chunk_same_id(store: QdrantStore) -> None:
    store.upsert([_point("dup")], tenant_id="B")
    store.upsert([_point("dup")], tenant_id="B")
    ids = [c[2]["points"][0].id for c in fake(store).calls]
    assert ids[0] == ids[1]


@pytest.mark.parametrize(
    ("vector", "limit", "facets", "message"),
    [
        ([0.1], 10, None, "vector length must be"),
        ([0.1, float("nan"), 0.3], 10, None, "vector values must be finite"),
        (V, 10, {"color": "x"}, "unknown facet key"),
        (V, 0, None, "limit must be 1 to"),
        (V, 101, None, "limit must be 1 to"),
    ],
)
def test_validation_before_network(
    store: QdrantStore, vector: list[float], limit: int, facets: Any, message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        store.search(vector, limit=limit, facets=facets)
    assert fake(store).calls == []


@pytest.mark.parametrize("value", ["", [], [""], 5])
def test_facet_value_rules(store: QdrantStore, value: Any) -> None:
    with pytest.raises(ValueError, match="needs a non-empty str or list of str"):
        store.search(V, facets={"area": value})
    with pytest.raises(ValueError, match="needs a non-empty str or list of str"):
        store.count(facets={"area": value})
    assert fake(store).calls == []


def test_empty_upsert(store: QdrantStore) -> None:
    assert store.upsert([]) == 0
    assert fake(store).calls == []


def test_list_facet(store: QdrantStore) -> None:
    store.search(V, tenant_id="A", facets={"area": ["tax", "family"]})
    flt = fake(store).calls[0][2]["query_filter"]
    assert flt == Filter(
        must=[
            FieldCondition(key="tenant", match=MatchAny(any=["A", SHARED_VALUE])),
            FieldCondition(key="area", match=MatchAny(any=["tax", "family"])),
        ]
    )
    assert _filter("A", {"area": "tax"}).must[1] == FieldCondition(  # type: ignore[index]
        key="area", match=MatchAny(any=["tax"])
    )


def test_hit_payload_is_clean(store: QdrantStore) -> None:
    fake(store).points = [
        SimpleNamespace(score=0.5, payload={"tenant": "A", "chunk_id": "c1", "area": "tax"})
    ]
    hits = store.search(V, tenant_id="A")
    assert hits[0].chunk_id == "c1"
    assert hits[0].score == 0.5
    assert dict(hits[0].payload) == {"area": "tax"}
    call = fake(store).calls[0][2]
    assert call["with_payload"] is True


def test_count_is_exact(store: QdrantStore) -> None:
    assert store.count(tenant_id="A") == 7
    assert fake(store).calls[0][2]["exact"] is True


def test_ensure_collection_creates(store: QdrantStore) -> None:
    store.ensure_collection()
    names = fake(store).names()
    assert names[:4] == [
        "collection_exists",
        "create_collection",
        "update_collection_aliases",
        "get_collection",
    ]
    assert names.count("create_payload_index") == 6
    _, args, kw = fake(store).calls[1]
    assert args == (OWN,)
    params = VectorParams(size=SIZE, distance=Distance.COSINE, on_disk=True)
    assert kw["vectors_config"] == {VECTOR: params}
    assert fake(store).aliases == {"col": OWN}
    assert kw["on_disk_payload"] is True
    keys = [c[2]["field_name"] for c in fake(store).calls[4:]]
    assert keys == ["tenant", "area", "jurisdiction", "type", "status", "document_id"]


def test_ensure_collection_on_conflict(store: QdrantStore) -> None:
    fake(store).create_error = _resp(409)
    store.ensure_collection()
    assert fake(store).names().count("create_payload_index") == 6


def test_ensure_collection_keeps_the_collection_behind_the_alias(store: QdrantStore) -> None:
    fake(store).aliases["col"] = "older"
    store.ensure_collection()
    assert "create_collection" not in fake(store).names()
    assert fake(store).aliases == {"col": "older"}


@pytest.mark.parametrize(
    "params",
    [
        {VECTOR: VectorParams(size=SIZE + 1, distance=Distance.COSINE)},
        {VECTOR: VectorParams(size=SIZE, distance=Distance.DOT)},
        {"model-other": VectorParams(size=SIZE, distance=Distance.COSINE)},
        VectorParams(size=SIZE, distance=Distance.COSINE),
        None,
    ],
)
def test_ensure_collection_mismatch(store: QdrantStore, params: Any) -> None:
    fake(store).aliases["col"] = "older"
    fake(store).params = params
    with pytest.raises(VectorStoreError) as info:
        store.ensure_collection()
    assert str(info.value) == (
        "qdrant ensure_collection failed: the collection is for another embedding model, document "
        "prefix or vector size than the settings. It was not changed. See docs/operations.md"
    )
    assert "create_payload_index" not in fake(store).names()


def test_ensure_collection_in_parallel(store: QdrantStore) -> None:
    errors: list[Exception] = []

    def run() -> None:
        try:
            store.ensure_collection()
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=run) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []


def test_missing_collection(store: QdrantStore) -> None:
    fake(store).fail = _resp(404)
    for op in (
        lambda: store.upsert([_point()], tenant_id="A"),
        lambda: store.search(V),
        lambda: store.count(),
    ):
        with pytest.raises(VectorStoreError):
            op()
    assert "create_collection" not in fake(store).names()


def test_error_message_is_safe(store: QdrantStore) -> None:
    fake(store).fail = httpx.ConnectError(f"http://host:6333 {FAKE_API_KEY}")
    ops = {
        "upsert": lambda: store.upsert([_point()], tenant_id="A"),
        "search": lambda: store.search(V),
        "count": lambda: store.count(),
        "ensure_collection": lambda: store.ensure_collection(),
    }
    for name, op in ops.items():
        with pytest.raises(VectorStoreError) as info:
            op()
        assert str(info.value) == f"qdrant {name} failed: ConnectError"
        assert info.value.operation == name
        assert info.value.__cause__ is None
        assert info.value.__suppress_context__ is True


def test_key_over_http(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(q, "QdrantClient", FakeClient)
    with pytest.raises(VectorStoreError) as info:
        QdrantStore(_settings("http://example.com:6333", FAKE_API_KEY))
    assert info.value.operation == "configure"
    assert FAKE_API_KEY not in str(info.value)
    assert "example.com" not in str(info.value)


def test_key_over_http_with_opt_in(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(q, "QdrantClient", FakeClient)
    with QdrantStore(_settings("http://qdrant:6333", FAKE_API_KEY, allow_http_key=True)) as s:
        assert fake(s).kwargs["api_key"] == FAKE_API_KEY
        assert fake(s).kwargs["trust_env"] is False
        assert fake(s).kwargs["check_compatibility"] is False


def test_proxy_settings_apply_without_opt_in(store: QdrantStore) -> None:
    assert fake(store).kwargs["trust_env"] is True
    assert fake(store).kwargs["check_compatibility"] is True


def test_context_manager_closes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(q, "QdrantClient", FakeClient)
    with QdrantStore(_settings()) as s:
        assert isinstance(s, QdrantStore)


def _document(document_id: str) -> FieldCondition:
    return FieldCondition(key="document_id", match=MatchAny(any=[document_id]))


def test_delete_document_selects_every_point_of_the_document(store: QdrantStore) -> None:
    store.delete_document("d1")
    ((name, args, kw),) = fake(store).calls
    assert (name, args) == ("delete", ("col",))
    assert kw == {"points_selector": Filter(must=[_document("d1")]), "wait": True}


def test_delete_document_from_a_position(store: QdrantStore) -> None:
    store.delete_document("d1", from_position=3)
    tail = FieldCondition(key="position", range=Range(gte=3))
    assert fake(store).calls[0][2]["points_selector"] == Filter(must=[_document("d1"), tail])


def test_set_document_facets_sets_values_and_removes_absent_keys(store: QdrantStore) -> None:
    store.set_document_facets("d1", {"status": "approved", "area": "tax", "type": None})
    first, second = fake(store).calls
    flt = Filter(must=[_document("d1")])
    assert first[0] == "set_payload"
    assert first[2] == {
        "payload": {"status": "approved", "area": "tax"},
        "points": flt,
        "wait": True,
    }
    assert second[0] == "delete_payload"
    assert second[2] == {"keys": ["type"], "points": flt, "wait": True}


def test_set_document_facets_with_only_values_makes_one_call(store: QdrantStore) -> None:
    store.set_document_facets("d1", {"status": "approved"})
    store.set_document_facets("d1", {"area": None})
    assert fake(store).names() == ["set_payload", "delete_payload"]


@pytest.mark.parametrize("key", ["tenant", "document_id", "chunk_id"])
def test_set_document_facets_refuses_other_keys(store: QdrantStore, key: str) -> None:
    with pytest.raises(ValueError, match=f"unknown facet key: {key}"):
        store.set_document_facets("d1", {key: "x"})
    assert fake(store).calls == []


@pytest.mark.parametrize("document_id", ["", None, 5])
def test_document_calls_refuse_a_bad_id(store: QdrantStore, document_id: Any) -> None:
    with pytest.raises(ValueError, match="document_id must be a non-empty str"):
        store.delete_document(document_id)
    with pytest.raises(ValueError, match="document_id must be a non-empty str"):
        store.set_document_facets(document_id, {"status": "approved"})
    assert fake(store).calls == []


def test_document_calls_wrap_client_errors(store: QdrantStore) -> None:
    fake(store).fail = _resp(500)
    with pytest.raises(VectorStoreError, match="delete_document"):
        store.delete_document("d1")
    with pytest.raises(VectorStoreError, match="set_document_facets"):
        store.set_document_facets("d1", {"status": "approved"})


def test_document_id_pages_follows_the_offset(store: QdrantStore) -> None:
    def record(document_id: str) -> Any:
        return SimpleNamespace(payload={"document_id": document_id})

    fake(store).pages = [([record("a"), record("b")], "next"), ([record("c")], None)]
    assert list(store.document_id_pages(2)) == [["a", "b"], ["c"]]
    first, second = (c[2] for c in fake(store).calls)
    assert (first["offset"], second["offset"], first["limit"]) == (None, "next", 2)
    assert first["with_payload"] == ["document_id"]


def test_document_id_pages_wraps_client_errors(store: QdrantStore) -> None:
    fake(store).fail = _resp(500)
    with pytest.raises(VectorStoreError, match="document_id_pages"):
        list(store.document_id_pages(2))


def test_nearest_gives_document_and_position(store: QdrantStore) -> None:
    payload = {"chunk_id": "d:2", "document_id": "d", "position": 2, "tenant": SHARED_VALUE}
    fake(store).points = [SimpleNamespace(payload=payload, score=0.5)]
    assert store.nearest(V, limit=7, facets={"status": "approved"}) == [VectorMatch("d", 2, 0.5)]
    assert fake(store).calls[0][2]["limit"] == 7


# -- alias and rebuild ----------------------------------------------------------


@pytest.fixture
def target(monkeypatch: pytest.MonkeyPatch) -> QdrantStore:
    """The store of a rebuild for another model."""
    monkeypatch.setattr(q, "QdrantClient", FakeClient)
    return QdrantStore(_settings(), rebuild_for=VectorSpace("model-b", SIZE + 1, ""))


def test_reads_and_writes_go_through_the_alias_with_the_vector_of_the_model(
    store: QdrantStore,
) -> None:
    store.upsert([_point()], tenant_id="A")
    store.search(V)
    (_, upsert_args, upsert), (_, query_args, query) = fake(store).calls
    assert (upsert_args, query_args) == (("col",), ("col",))
    assert upsert["points"][0].vector == {VECTOR: V}
    assert query["using"] == VECTOR


def test_a_rebuild_works_on_its_own_collection_and_leaves_the_alias(target: QdrantStore) -> None:
    fake(target).aliases["col"] = OWN
    name = target._collection
    assert name.startswith("col--")
    assert name != OWN
    fake(target).params = {
        target._vector_name: VectorParams(size=SIZE + 1, distance=Distance.COSINE)
    }
    target.ensure_collection()
    target.delete_document("d1")
    assert fake(target).calls[-1][1] == (name,)
    assert fake(target).aliases == {"col": OWN}
    assert not target.is_live()


def test_make_live_moves_the_alias_in_one_call(target: QdrantStore) -> None:
    fake(target).aliases["col"] = OWN
    assert target.make_live() == OWN
    assert target.is_live()
    assert fake(target).names().count("update_collection_aliases") == 1
    assert "delete_collection" not in fake(target).names()
    # A repeat changes nothing.
    assert target.make_live() == target._collection
    assert fake(target).names().count("update_collection_aliases") == 1


def test_make_live_replaces_a_real_collection_with_the_name_of_the_alias(
    target: QdrantStore,
) -> None:
    fake(target).collections = {"col", target._collection}
    assert target.make_live() is None
    assert fake(target).collections == {target._collection}
    assert fake(target).aliases == {"col": target._collection}


def test_make_live_without_any_collection_before(target: QdrantStore) -> None:
    assert target.make_live() is None
    assert target.is_live()


def test_document_hash_goes_to_the_points_and_is_read_from_the_first(store: QdrantStore) -> None:
    store.set_document_hash("d1", "h1")
    fake(store).count_value = 1
    assert store.has_document("d1", "h1")
    (_, _, write), (_, _, read) = fake(store).calls
    assert write["payload"] == {"content_hash": "h1"}
    keys = {c.key: c.match.value for c in read["count_filter"].must}
    assert keys == {"document_id": "d1", "position": 0, "content_hash": "h1"}
    fake(store).count_value = 0
    assert not store.has_document("d1", "h1")


def test_alias_and_hash_calls_wrap_client_errors(store: QdrantStore) -> None:
    fake(store).fail = _resp(500)
    for call in (
        store.is_live,
        store.make_live,
        lambda: store.set_document_hash("d1", "h"),
        lambda: store.has_document("d1", "h"),
    ):
        with pytest.raises(VectorStoreError):
            call()


def test_a_failed_switch_is_a_store_error(
    target: QdrantStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(steps: object) -> None:
        raise _resp(500)

    monkeypatch.setattr(fake(target), "update_collection_aliases", fail)
    with pytest.raises(VectorStoreError, match="make_live"):
        target.make_live()


def test_similar_filters_both_calls_by_tenant_and_excludes_the_source(store: QdrantStore) -> None:
    client = fake(store)
    client.pages = [([SimpleNamespace(id="p1"), SimpleNamespace(id="p2")], None)]
    hit = SimpleNamespace(payload={"document_id": "other", "position": 3}, score=0.8)
    client.groups = [SimpleNamespace(hits=[hit])]
    with tenant_context("A"):
        found = store.similar("doc", limit=20, facets={"status": "approved"})
    assert found == [VectorMatch("other", 3, 0.8)]
    scroll, query = client.calls[0][2], client.calls[1][2]
    tenants = FieldCondition(key="tenant", match=MatchAny(any=["A", SHARED_VALUE]))
    assert scroll["scroll_filter"].must[0] == tenants
    assert scroll["scroll_filter"].must[1].match.value == "doc"
    assert scroll["limit"] == 256
    assert query["query_filter"].must[0] == tenants
    assert query["query_filter"].must[1].key == "status"
    assert query["query_filter"].must_not[0].match.value == "doc"
    assert query["query"].recommend.positive == ["p1", "p2"]
    assert (query["group_by"], query["group_size"], query["limit"]) == ("document_id", 1, 20)


def test_similar_without_points_asks_no_second_question(store: QdrantStore) -> None:
    fake(store).pages = [([], None)]
    assert store.similar("doc", limit=5, facets={}) == []
    assert fake(store).names() == ["scroll"]


@pytest.mark.parametrize(("document_id", "limit"), [("", 5), ("doc", 0), ("doc", 101)])
def test_similar_refuses_bad_arguments(store: QdrantStore, document_id: str, limit: int) -> None:
    with pytest.raises(ValueError, match="must be"):
        store.similar(document_id, limit=limit, facets={})
    assert fake(store).names() == []


def test_similar_wraps_a_client_failure(store: QdrantStore) -> None:
    fake(store).fail = _resp(404)
    with pytest.raises(VectorStoreError):
        store.similar("doc", limit=5, facets={})

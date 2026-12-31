"""QdrantLawStore against the in-memory mode of the Qdrant client."""

from collections.abc import Iterator

import httpx
import pytest
from qdrant_client import QdrantClient
from qdrant_client.http.exceptions import UnexpectedResponse

from config.settings import get_settings
from storage import qdrant_law
from storage.qdrant import VectorStoreError
from storage.qdrant_law import LawPoint, QdrantLawStore

LAW, HASH = "DU/2000/1", "a" * 64


@pytest.fixture
def store(monkeypatch: pytest.MonkeyPatch) -> Iterator[QdrantLawStore]:
    monkeypatch.setenv("QDRANT_VECTOR_SIZE", "2")
    get_settings.cache_clear()
    monkeypatch.setattr(qdrant_law, "QdrantClient", lambda **_: QdrantClient(":memory:"))
    with QdrantLawStore() as made:
        made.ensure_collection()
        made.ensure_collection()
        yield made
    get_settings.cache_clear()


def test_finds_what_was_written(store: QdrantLawStore) -> None:
    wordings = {(LAW, "1", HASH): "Dział I", (LAW, "2", HASH): ""}
    assert store.missing(wordings) == set(wordings)

    store.upsert(
        [
            LawPoint(LAW, "1", HASH, 0, [1.0, 0.0], "Dział I"),
            LawPoint(LAW, "2", HASH, 1, [0.0, 1.0]),
        ]
    )

    assert store.missing(wordings) == {(LAW, "2", HASH)}
    # The article moved: its vectors are made again with the new place.
    assert (LAW, "1", HASH) in store.missing({(LAW, "1", HASH): "Dział II"})
    best = store.nearest([1.0, 0.1], limit=5)[0]
    assert (best.law_key, best.article, best.content_hash) == (LAW, "1", HASH)


@pytest.mark.parametrize(
    "call",
    [
        lambda s: s.ensure_collection(),
        lambda s: s.missing({(LAW, "1", HASH): ""}),
        lambda s: s.upsert([LawPoint(LAW, "1", HASH, 0, [1.0, 0.0])]),
        lambda s: s.nearest([1.0, 0.0], limit=1),
    ],
)
def test_a_failure_has_no_detail(
    store: QdrantLawStore, monkeypatch: pytest.MonkeyPatch, call: object
) -> None:
    def down(*_: object, **__: object) -> None:
        raise httpx.ConnectError("secret")

    for name in ("collection_exists", "retrieve", "upsert", "query_points"):
        monkeypatch.setattr(store._client, name, down)

    with pytest.raises(VectorStoreError) as error:
        call(store)  # type: ignore[operator]
    assert "secret" not in str(error.value)


def test_without_a_collection_everything_is_missing(
    store: QdrantLawStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(status: int) -> None:
        def retrieve(*_: object, **__: object) -> None:
            raise UnexpectedResponse(status, "", b"", httpx.Headers())

        monkeypatch.setattr(store._client, "retrieve", retrieve)

    fail(404)
    assert store.missing({(LAW, "1", HASH): ""}) == {(LAW, "1", HASH)}
    fail(500)
    with pytest.raises(VectorStoreError):
        store.missing({(LAW, "1", HASH): ""})

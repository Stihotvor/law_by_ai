"""The update task with real PostgreSQL; only the Sejm API is faked."""

import json
import uuid
from collections.abc import Iterator
from datetime import date

import httpx
import pytest
from minio import Minio
from qdrant_client import QdrantClient
from sqlalchemy import create_engine, text

from agents.law_versions import SejmActSource
from config.settings import get_settings
from core.embeddings import EmbeddingClient
from core.law_versions.search import LawWordingSearch
from plugins.relational_db.law_versions import PostgresLawVersionStore
from storage.advisory_lock import advisory_lock
from storage.qdrant_law import QdrantLawStore
from tasks import law_versions as task
from tasks.celery_app import UPDATE_LAW_VERSIONS, app

pytestmark = pytest.mark.integration

LAW, FIRST = "ZZ/2000/2", "ZZ/2022/2"
CHANGED = "2026-01-01T00:00:00"
HTML = (
    '<div class="unit unit_arti" data-id="arti_1"><h3>1.</h3>'
    '<div class="unit-inner"><div data-template="xText">Treść.</div></div></div></html>'
)


ASKED: list[str] = []


def _sejm(request: httpx.Request) -> httpx.Response:
    path = request.url.path.removeprefix("/eli/acts/")
    ASKED.append(path)
    if path == f"{FIRST}/text.html":
        return httpx.Response(200, text=HTML)
    if path == FIRST:
        return httpx.Response(
            200, json={"legalStatusDate": "2022-01-01", "textHTML": True, "changeDate": CHANGED}
        )
    if path == LAW:
        return httpx.Response(200, json={"title": "Ustawa z dnia 1 marca 2000 r. - Test."})
    return httpx.Response(404)


SIZE = 4


def _embedder() -> EmbeddingClient:
    def answer(request: httpx.Request) -> httpx.Response:
        count = len(json.loads(request.content)["input"])
        data = [{"index": i, "embedding": [1.0] * SIZE} for i in range(count)]
        return httpx.Response(200, json={"data": data})

    return EmbeddingClient(transport=httpx.MockTransport(answer))


def _files() -> Minio:
    cfg = get_settings()
    return Minio(
        cfg.minio_endpoint,
        access_key=cfg.minio_access_key,
        secret_key=cfg.minio_secret_key,
        secure=cfg.minio_secure,
    )


@pytest.fixture
def rows(owner_url: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("LAW_VERSIONS", f"ZZ/2000/404:{FIRST},{LAW}:{FIRST}")
    monkeypatch.setenv("SEJM_MIN_INTERVAL", "0.001")
    collection = f"law_task_{uuid.uuid4().hex}"
    monkeypatch.setenv("QDRANT_COLLECTION", collection)
    monkeypatch.setenv("QDRANT_VECTOR_SIZE", str(SIZE))
    monkeypatch.setenv("EMBEDDING_BASE_URL", "http://127.0.0.1:1/v1")
    monkeypatch.setenv("EMBEDDING_MODEL", "fake")
    bucket = f"law-task-{uuid.uuid4().hex}"
    monkeypatch.setenv("MINIO_BUCKET", bucket)
    get_settings.cache_clear()
    files = _files()
    files.make_bucket(bucket)
    monkeypatch.setattr(task, "EmbeddingClient", _embedder)
    # Each law closes its source, and the client with it.
    monkeypatch.setattr(
        task,
        "SejmActSource",
        lambda archive: SejmActSource(httpx.Client(transport=httpx.MockTransport(_sejm)), archive),
    )
    yield
    for saved in files.list_objects(bucket, recursive=True):
        files.remove_object(bucket, str(saved.object_name))
    files.remove_bucket(bucket)
    cfg = get_settings()
    qdrant = QdrantClient(url=cfg.qdrant_url, api_key=cfg.qdrant_api_key or None)
    for found in qdrant.get_collections().collections:
        if found.name.startswith(collection):
            qdrant.delete_collection(found.name)
    qdrant.close()
    engine = create_engine(owner_url)
    with engine.begin() as connection:
        connection.execute(text("DELETE FROM law_version WHERE law_key = :law"), {"law": LAW})
        connection.execute(text("DELETE FROM source_file WHERE address LIKE '%/ZZ/%'"))
    engine.dispose()
    get_settings.cache_clear()


@pytest.mark.usefixtures("rows", "eager_celery")
def test_saves_indexes_and_finds_each_law(postgres_url: str) -> None:
    counts = app.tasks[UPDATE_LAW_VERSIONS].delay().get()

    assert counts == {"saved": 1, "unchanged": 0, "failed": 1, "unindexed": 0, "busy": 0}
    engine = create_engine(postgres_url)
    with _embedder() as embedder, QdrantLawStore() as vectors:
        search = LawWordingSearch(PostgresLawVersionStore(engine), embedder, vectors, 0.5)
        hits = search.search("treść", date(2022, 1, 1))
        assert search.search("treść", date(2021, 12, 31)) == []
    engine.dispose()
    assert [(hit.law_key, hit.version.article) for hit in hits] == [(LAW, "1")]


@pytest.mark.usefixtures("rows", "eager_celery")
def test_the_next_run_reads_the_saved_text(postgres_url: str) -> None:
    app.tasks[UPDATE_LAW_VERSIONS].delay().get()
    ASKED.clear()

    counts = app.tasks[UPDATE_LAW_VERSIONS].delay().get()

    assert counts == {"saved": 0, "unchanged": 1, "failed": 1, "unindexed": 0, "busy": 0}
    assert f"{FIRST}/text.html" not in ASKED
    assert {LAW, FIRST} <= set(ASKED)  # the records are read each time


@pytest.mark.usefixtures("rows", "eager_celery")
def test_a_second_run_changes_nothing(postgres_url: str) -> None:
    engine = create_engine(postgres_url)
    with engine.connect() as other, advisory_lock(other, task.UPDATE_LOCK_KEY, 0):
        counts = app.tasks[UPDATE_LAW_VERSIONS].delay().get()
    stored = PostgresLawVersionStore(engine).newest(LAW)
    engine.dispose()

    assert counts == {"saved": 0, "unchanged": 0, "failed": 0, "unindexed": 0, "busy": 1}
    assert stored == []

"""EmbeddingClient: batches, order, limits and errors, with a mock transport and a real socket."""

from __future__ import annotations

import json
import math
import os
import socket
import threading
import time
import tracemalloc
from collections.abc import Callable
from typing import Any

import httpx
import pytest
from fakes.embeddings import embedding_server, fake_vector

from config.settings import Settings
from core.embeddings import (
    EmbeddingClient,
    EmbeddingConfigError,
    EmbeddingError,
    EmbeddingTimeoutError,
    VectorSpace,
)

DIM = 8
KEY = "sekret-key"
TEXT = "private-text"
Handler = Callable[[httpx.Request], httpx.Response]


@pytest.fixture(autouse=True)
def env(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    """No env file; a small dimension and a base URL that no test can reach."""
    monkeypatch.setattr("config.settings.load_env", lambda *a, **k: None)
    for name in list(os.environ):
        if name.startswith("EMBEDDING_"):
            monkeypatch.delenv(name)
    monkeypatch.setenv("EMBEDDING_BASE_URL", "https://embed.test/v1/")
    monkeypatch.setenv("EMBEDDING_API_KEY", KEY)
    monkeypatch.setenv("EMBEDDING_MODEL", "m1")
    monkeypatch.setenv("QDRANT_VECTOR_SIZE", str(DIM))
    return monkeypatch


def _client(handler: Handler) -> EmbeddingClient:
    return EmbeddingClient(Settings(), transport=httpx.MockTransport(handler))


def _reply(data: Any) -> Handler:
    return lambda _request: httpx.Response(200, json={"data": data})


def _fail(handler: Handler, texts: list[str] | None = None) -> EmbeddingError:
    with _client(handler) as client, pytest.raises(EmbeddingError) as info:
        client.embed_documents(texts or [TEXT])
    error = info.value
    assert error.__cause__ is None
    for secret in (KEY, "embed.test", TEXT):
        assert secret not in str(error)
    return error


QUERY_PREFIX = "task: search result | query: "
DOCUMENT_PREFIX = "title: none | text: "


def _sent(env: pytest.MonkeyPatch) -> tuple[list[str], list[str]]:
    """Return the texts that the server got for one query and for two documents."""
    env.setenv("EMBEDDING_API_KEY", "")
    env.setenv("EMBEDDING_BATCH_SIZE", "1")
    with embedding_server(DIM) as server:
        env.setenv("EMBEDDING_BASE_URL", server.base_url)
        with EmbeddingClient(Settings()) as client:
            client.embed_query("pytanie")
            queries = list(server.texts)
            client.embed_documents(["a", "b"])
    return queries, server.texts[1:]


def test_a_query_and_a_document_get_their_own_prefix(env: pytest.MonkeyPatch) -> None:
    assert _sent(env) == (
        [f"{QUERY_PREFIX}pytanie"],
        [f"{DOCUMENT_PREFIX}a", f"{DOCUMENT_PREFIX}b"],
    )


def test_the_prefixes_come_from_the_settings_and_can_be_empty(env: pytest.MonkeyPatch) -> None:
    env.setenv("EMBEDDING_QUERY_PREFIX", "q: ")
    env.setenv("EMBEDDING_DOCUMENT_PREFIX", "")
    assert _sent(env) == (["q: pytanie"], ["a", "b"])


@pytest.mark.parametrize(
    ("prefix", "sent"),
    [
        (None, ["title: Tytuł I Dział II | text: a", f"{DOCUMENT_PREFIX}b"]),
        ("passage: ", ["passage: a", "passage: b"]),
    ],
)
def test_a_title_takes_the_place_of_none(
    env: pytest.MonkeyPatch, prefix: str | None, sent: list[str]
) -> None:
    env.setenv("EMBEDDING_API_KEY", "")
    if prefix is not None:
        env.setenv("EMBEDDING_DOCUMENT_PREFIX", prefix)
    with embedding_server(DIM) as server:
        env.setenv("EMBEDDING_BASE_URL", server.base_url)
        with EmbeddingClient(Settings()) as client:
            client.embed_documents(["a", "b"], ["Tytuł I |\n Dział II", " "])
    assert server.texts == sent


def test_query_and_document_vectors_of_the_fake_model_compare(env: pytest.MonkeyPatch) -> None:
    env.setenv("EMBEDDING_API_KEY", "")
    with embedding_server(DIM) as server:
        env.setenv("EMBEDDING_BASE_URL", server.base_url)
        with EmbeddingClient(Settings()) as client:
            assert client.embed_query("wniosek") == client.embed_documents(["wniosek"])[0]


def test_a_blank_query_is_refused() -> None:
    with _client(_reply([])) as client, pytest.raises(ValueError, match="blank"):
        client.embed_query("  ")


def test_three_texts_give_three_vectors(env: pytest.MonkeyPatch) -> None:
    env.setenv("EMBEDDING_API_KEY", "")
    with embedding_server(DIM) as server:
        env.setenv("EMBEDDING_BASE_URL", server.base_url)
        with EmbeddingClient(Settings()) as client:
            vectors = client.embed_documents(["jeden", "dwa", "trzy"])
            assert client.dimension == DIM

    assert vectors == [fake_vector(t, DIM) for t in ("jeden", "dwa", "trzy")]
    assert all(len(v) == DIM for v in vectors)


@pytest.mark.parametrize("batch", [1, 7, 32, 100, 512])
def test_number_of_calls_is_the_text_count_over_the_batch_size(
    env: pytest.MonkeyPatch, batch: int
) -> None:
    env.setenv("EMBEDDING_API_KEY", "")
    env.setenv("EMBEDDING_BATCH_SIZE", str(batch))
    texts = [f"tekst {i}" for i in range(100)]
    with embedding_server(DIM) as server:
        env.setenv("EMBEDDING_BASE_URL", server.base_url)
        with EmbeddingClient(Settings()) as client:
            vectors = client.embed_documents(texts)
            assert client.batch_size == batch

    assert len(server.batches) == math.ceil(100 / batch)
    assert sum(server.batches) == 100
    assert vectors == [fake_vector(t, DIM) for t in texts]


def test_request_holds_model_texts_and_key() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"data": [{"index": 0, "embedding": [0.0] * DIM}]})

    with _client(handler) as client:
        client.embed_documents([TEXT])

    (request,) = seen
    assert str(request.url) == "https://embed.test/v1/embeddings"
    assert json.loads(request.content) == {"model": "m1", "input": [DOCUMENT_PREFIX + TEXT]}
    assert request.headers["authorization"] == f"Bearer {KEY}"


def test_vectors_follow_the_index_not_the_reply_order() -> None:
    data = [{"index": 1, "embedding": [2] * DIM}, {"index": 0, "embedding": [1] * DIM}]

    with _client(_reply(data)) as client:
        assert client.embed_documents(["a", "b"]) == [[1.0] * DIM, [2.0] * DIM]


def test_no_texts_make_no_call() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        raise AssertionError("no call expected")

    with _client(handler) as client:
        assert client.embed_documents([]) == []


@pytest.mark.parametrize("text", ["", "  \n"])
def test_blank_text_is_refused(text: str) -> None:
    with _client(_reply([])) as client, pytest.raises(ValueError, match="blank"):
        client.embed_documents(["ok", text])


def test_other_dimension_names_both_numbers() -> None:
    error = _fail(_reply([{"index": 0, "embedding": [0.1] * 5}]))

    assert "5 numbers" in str(error)
    assert f"QDRANT_VECTOR_SIZE is {DIM}" in str(error)


GOOD = [0.1] * DIM


@pytest.mark.parametrize(
    "data",
    [
        None,
        [],
        "x",
        [GOOD],
        [{"index": 0}],
        [{"embedding": GOOD}],
        [{"index": 1, "embedding": GOOD}],
        [{"index": -1, "embedding": GOOD}],
        [{"index": True, "embedding": GOOD}],
        [{"index": 0, "embedding": ["a"] * DIM}],
        [{"index": 0, "embedding": [True] * DIM}],
        [{"index": 0, "embedding": GOOD}, {"index": 1, "embedding": GOOD}],
        [{"index": 0, "embedding": [10**400] * DIM}],
    ],
)
def test_other_reply_shapes_are_errors(data: Any) -> None:
    assert "shape" in str(_fail(_reply(data)))


def test_the_same_index_twice_is_an_error() -> None:
    data = [{"index": 0, "embedding": GOOD}] * 2
    assert "shape" in str(_fail(_reply(data), ["a", "b"]))


@pytest.mark.parametrize(
    "body",
    [b"not json", b"[]", b"[" * 50_000, b'{"data":[{"index":0,"embedding":[NaN,0,0,0,0,0,0,0]}]}'],
)
def test_raw_bodies_that_are_no_reply(body: bytes) -> None:
    assert "shape" in str(_fail(lambda _r: httpx.Response(200, content=body)))


@pytest.mark.parametrize("status", [302, 401, 404, 500])
def test_http_status_is_reported(status: int) -> None:
    error = _fail(lambda _r: httpx.Response(status, text=TEXT))

    assert error.status_code == status


def test_too_large_reply_is_refused() -> None:
    error = _fail(lambda _r: httpx.Response(200, content=b" " * (100 * 1024)))

    assert "too large" in str(error)


def test_compressed_reply_is_refused() -> None:
    reply = httpx.Response(200, headers={"content-encoding": "gzip"}, stream=httpx.ByteStream(b""))

    assert "compressed" in str(_fail(lambda _r: reply))


def test_connection_error_is_an_embedding_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("embed.test refused", request=request)

    assert "ConnectError" in str(_fail(handler))


def test_timeout_is_a_clear_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    error = _fail(handler)

    assert isinstance(error, EmbeddingTimeoutError)
    assert "timed out" in str(error)


def test_slow_body_stops_at_the_deadline(env: pytest.MonkeyPatch) -> None:
    env.setenv("EMBEDDING_TIMEOUT", "0.05")

    class Slow(httpx.SyncByteStream):
        def __iter__(self) -> Any:
            for _ in range(20):
                time.sleep(0.02)
                yield b" "

    assert isinstance(_fail(lambda _r: httpx.Response(200, stream=Slow())), EmbeddingTimeoutError)


def test_a_caller_can_set_a_shorter_timeout(env: pytest.MonkeyPatch) -> None:
    env.setenv("EMBEDDING_TIMEOUT", "60")
    client = EmbeddingClient(Settings(), timeout=0.5)
    assert client._timeout == 0.5
    client.close()


def test_silent_server_stops_at_the_deadline(env: pytest.MonkeyPatch) -> None:
    listener = socket.create_server(("127.0.0.1", 0))
    held: list[socket.socket] = []
    thread = threading.Thread(target=lambda: held.append(listener.accept()[0]), daemon=True)
    thread.start()
    env.setenv("EMBEDDING_API_KEY", "")
    env.setenv("EMBEDDING_BASE_URL", f"http://127.0.0.1:{listener.getsockname()[1]}/v1")
    env.setenv("EMBEDDING_TIMEOUT", "0.4")
    started = time.monotonic()
    try:
        with EmbeddingClient(Settings()) as client, pytest.raises(EmbeddingTimeoutError):
            client.embed_documents([TEXT])
    finally:
        listener.close()
        for conn in held:
            conn.close()
    assert time.monotonic() - started < 2


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("EMBEDDING_BASE_URL", ""),
        ("EMBEDDING_BASE_URL", "ftp://embed.test"),
        ("EMBEDDING_BASE_URL", "https://user:pw@embed.test/v1"),
        ("EMBEDDING_BASE_URL", "http://embed.test/v1"),
        ("EMBEDDING_MODEL", ""),
        ("EMBEDDING_API_KEY", "a\nb"),
        ("EMBEDDING_API_KEY", "ł"),
    ],
)
def test_bad_settings_are_refused(env: pytest.MonkeyPatch, name: str, value: str) -> None:
    env.setenv(name, value)

    with pytest.raises(EmbeddingConfigError) as info:
        EmbeddingClient(Settings())

    assert "embed.test" not in str(info.value)
    assert KEY not in str(info.value)


@pytest.mark.parametrize("value", ["0", "513", "x"])
def test_bad_batch_size_is_refused(env: pytest.MonkeyPatch, value: str) -> None:
    env.setenv("EMBEDDING_BATCH_SIZE", value)

    with pytest.raises(ValueError, match="EMBEDDING_BATCH_SIZE"):
        EmbeddingClient(Settings())


def test_peak_memory_of_a_large_job_is_logged(env: pytest.MonkeyPatch) -> None:
    """100 texts with 1024 numbers each; ``pytest -s`` or ``-rP`` shows the peak."""
    env.setenv("EMBEDDING_API_KEY", "")
    env.setenv("QDRANT_VECTOR_SIZE", "1024")
    with embedding_server(1024) as server:
        env.setenv("EMBEDDING_BASE_URL", server.base_url)
        tracemalloc.start()
        with EmbeddingClient(Settings()) as client:
            client.embed_documents([f"tekst {i}" for i in range(100)])
        peak = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()

    print(f"embedding client peak memory (with the fake server): {peak / 2**20:.1f} MiB")
    assert peak < 64 * 2**20


def test_a_vector_space_depends_on_the_model_and_the_document_prefix() -> None:
    space = VectorSpace("m", 3, "text: ")
    assert space.key == VectorSpace("m", 3, "text: ").key
    assert len({space.key, VectorSpace("n", 3, "text: ").key, VectorSpace("m", 3, "").key}) == 3


def test_a_given_space_replaces_model_and_document_prefix(env: pytest.MonkeyPatch) -> None:
    env.setenv("EMBEDDING_API_KEY", "")
    with embedding_server(DIM) as server:
        env.setenv("EMBEDDING_BASE_URL", server.base_url)
        with EmbeddingClient(Settings(), space=VectorSpace("new", DIM, "new: ")) as client:
            client.embed_documents(["a"])
        assert server.texts == ["new: a"]

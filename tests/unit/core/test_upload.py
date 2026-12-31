"""The one upload slot in Redis (a fake client; the real one is in the integration test)."""

from __future__ import annotations

from typing import Any

import pytest

from core import upload
from core.citations import Answer, NoReliableAnswer, ScoredHit, decide
from core.source_url import is_upload_url, normalize_source_url, upload_url


class _FakeRedis:
    def __init__(self) -> None:
        self.data: dict[str, bytes] = {}
        self.ttl: int | None = None

    def set(self, key: str, value: bytes, *, nx: bool, ex: int) -> Any:
        if nx and key in self.data:
            return None
        self.data[key], self.ttl = value, ex
        return True

    def get(self, key: str) -> bytes | None:
        return self.data.get(key)

    def eval(self, script: str, keys: int, key: str, value: bytes) -> int:
        """The compare-and-delete script; the real one runs in the integration test."""
        if self.data.get(key) != value:
            return 0
        del self.data[key]
        return 1


@pytest.fixture(autouse=True)
def fake(monkeypatch: pytest.MonkeyPatch) -> _FakeRedis:
    client = _FakeRedis()
    monkeypatch.setattr(upload, "_client", lambda: client)
    return client


def test_slot_holds_one_upload(fake: _FakeRedis) -> None:
    assert upload.put_upload(b"one")
    assert not upload.put_upload(b"two")
    assert fake.ttl == upload.SLOT_SECONDS


def test_take_returns_the_bytes_once() -> None:
    upload.put_upload(b"one")

    assert upload.take_upload(upload.digest_of(b"one")) == b"one"
    assert upload.take_upload(upload.digest_of(b"one")) is None


def test_take_leaves_other_bytes_in_the_slot(fake: _FakeRedis) -> None:
    upload.put_upload(b"one")

    assert upload.take_upload(upload.digest_of(b"two")) is None
    assert fake.data[upload.SLOT_KEY] == b"one"
    assert not upload.release_upload(b"two")
    assert upload.release_upload(b"one")
    assert not fake.data


URL = upload_url("a" * 64)


def test_upload_url_is_stable_under_normalization() -> None:
    assert is_upload_url(URL)
    assert normalize_source_url(URL) == URL


def _hit(url: str) -> ScoredHit:
    return ScoredHit(source_url=url, quote="q", retrieval_score=1.0, rerank_score=None)


def test_an_uploaded_file_can_be_cited() -> None:
    assert isinstance(decide([_hit(URL)], 0.5), Answer)


@pytest.mark.parametrize(
    "url",
    ["upload://file/abc", "upload://other/" + "a" * 64, URL + "/x", "upload://file/" + "A" * 64],
)
def test_other_upload_addresses_are_dropped(url: str) -> None:
    assert not is_upload_url(url)
    result = decide([_hit(url)], 0.5)
    assert isinstance(result, NoReliableAnswer)
    assert result.closest_sources == ()


def test_client_is_built_once_from_the_redis_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.undo()
    monkeypatch.setenv("REDIS_URL", "redis://example.invalid:6379/3")
    upload._client.cache_clear()
    try:
        client = upload._client()
        assert client is upload._client()
        assert client.connection_pool.connection_kwargs["db"] == 3
    finally:
        upload._client.cache_clear()

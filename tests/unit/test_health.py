"""Health check: probes run in parallel under one shared deadline and never raise."""

from __future__ import annotations

import logging
import threading
import time
from types import SimpleNamespace
from typing import Any

import pytest
from redis.backoff import NoBackoff
from redis.retry import Retry

from core import health as health_mod
from core.health import PROBE_TIMEOUT_S, health

SECRET = "s3cr3t-pw-9f2"  # noqa: S105 - test data


def _up() -> None:
    return None


def _fail() -> None:
    raise ConnectionError(SECRET)


def _slow_fail() -> None:
    time.sleep(1.0)
    raise ConnectionError(SECRET)


def _probes(pg: Any, rd: Any) -> dict[str, Any]:
    return {"postgres": pg, "redis": rd}


class _Redis:
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.closed = False

    def ping(self) -> bool:
        if self.fail:
            raise RuntimeError(SECRET)
        return True

    def close(self) -> None:
        self.closed = True


class _Conn:
    def __init__(self, engine: _Engine) -> None:
        self.engine = engine

    def __enter__(self) -> _Conn:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def execute(self, stmt: Any) -> None:
        self.engine.executed.append(str(stmt))
        if self.engine.fail:
            raise RuntimeError(SECRET)


class _Engine:
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.disposed = False
        self.executed: list[str] = []

    def connect(self) -> _Conn:
        return _Conn(self)

    def dispose(self) -> None:
        self.disposed = True


def _no_graph(*args: object, **kwargs: object) -> None:
    raise RuntimeError(SECRET)


@pytest.fixture
def settings(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = SimpleNamespace(
        postgres_url=f"postgresql+psycopg://admin:{SECRET}@db.internal:5432/law",
        redis_url=f"redis://admin:{SECRET}@cache.internal:6379/0",
        qdrant_url="http://vec.internal:6333",
        memgraph_url="bolt://graph.internal:7687",
        memgraph_user="admin",
        memgraph_password=SECRET,
        memgraph_timeout=2.0,
        memgraph_allow_plaintext=True,
    )
    monkeypatch.setattr(health_mod, "get_settings", lambda: fake)


def test_all_services_up() -> None:
    assert health(_probes(_up, _up)) == {"postgres": "up", "redis": "up", "status": "ok"}


def test_redis_down() -> None:
    start = time.monotonic()
    result = health(_probes(_up, _fail))
    assert result == {"postgres": "up", "redis": "down", "status": "degraded"}
    assert time.monotonic() - start < 3


def test_both_down_run_in_parallel() -> None:
    start = time.monotonic()
    result = health(_probes(_slow_fail, _slow_fail))
    assert result == {"postgres": "down", "redis": "down", "status": "degraded"}
    assert time.monotonic() - start < 1.9


def test_hanging_probe_is_down_after_timeout() -> None:
    release = threading.Event()
    start = time.monotonic()
    try:
        result = health(_probes(_up, lambda: release.wait(30)))
        elapsed = time.monotonic() - start
    finally:
        release.set()
    assert result == {"postgres": "up", "redis": "down", "status": "degraded"}
    assert PROBE_TIMEOUT_S <= elapsed < 3


def test_unexpected_exception_is_down() -> None:
    def boom() -> None:
        raise KeyError("x")

    result = health(_probes(boom, _up))
    assert result["postgres"] == "down"
    assert result["status"] == "degraded"


def test_redis_client_has_no_retry(settings: None, monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}
    client = _Redis()

    def from_url(url: str, **kwargs: Any) -> _Redis:
        captured.update(kwargs)
        return client

    monkeypatch.setattr(health_mod.redis.Redis, "from_url", from_url)
    result = health({"redis": health_mod.probe_redis})
    assert result["redis"] == "up"
    assert captured["retry"] == Retry(NoBackoff(), 0)
    assert captured["socket_connect_timeout"] == PROBE_TIMEOUT_S
    assert captured["socket_timeout"] == PROBE_TIMEOUT_S
    assert client.closed


@pytest.mark.parametrize("fail", [False, True])
def test_engine_is_disposed(settings: None, monkeypatch: pytest.MonkeyPatch, fail: bool) -> None:
    engine = _Engine(fail)
    captured: dict[str, Any] = {}

    def create_engine(url: str, **kwargs: Any) -> _Engine:
        captured.update(kwargs)
        return engine

    monkeypatch.setattr(health_mod, "create_engine", create_engine)
    monkeypatch.setattr(health_mod.redis.Redis, "from_url", lambda url, **kw: _Redis())
    monkeypatch.setattr(health_mod, "MemgraphStore", _no_graph)
    result = health()
    assert result["postgres"] == ("down" if fail else "up")
    assert engine.disposed
    assert engine.executed == ["SELECT 1"]
    assert captured["poolclass"] is health_mod.NullPool
    assert captured["connect_args"] == {
        "connect_timeout": 2,
        "options": "-c statement_timeout=2000",
    }


def test_no_secret_leaks(
    settings: None, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(health_mod, "create_engine", lambda url, **kw: _Engine(True))
    monkeypatch.setattr(health_mod.redis.Redis, "from_url", lambda url, **kw: _Redis(True))

    def refuse(url: str, **kw: Any) -> None:
        raise RuntimeError(SECRET)

    monkeypatch.setattr(health_mod.httpx, "get", refuse)
    monkeypatch.setattr(health_mod, "MemgraphStore", _no_graph)
    with caplog.at_level(logging.DEBUG):
        result = health()
    assert result == {
        "postgres": "down",
        "redis": "down",
        "qdrant": "down",
        "memgraph": "down",
        "status": "degraded",
    }
    for leaked in (
        SECRET,
        "admin",
        "db.internal",
        "cache.internal",
        "vec.internal",
        "graph.internal",
    ):
        assert leaked not in str(result)
        assert leaked not in repr(result)
        assert leaked not in caplog.text
    for record in caplog.records:
        assert record.exc_info is None
        assert record.getMessage() in {
            "health probe failed: postgres RuntimeError",
            "health probe failed: redis RuntimeError",
            "health probe failed: qdrant RuntimeError",
            "health probe failed: memgraph RuntimeError",
        }


def test_malformed_urls_are_down(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = SimpleNamespace(
        postgres_url="not-a-url",
        redis_url="",
        qdrant_url="not-a-url",
        memgraph_url="not-a-url",
        memgraph_user="",
        memgraph_password="",
        memgraph_timeout=2.0,
        memgraph_allow_plaintext=False,
    )
    monkeypatch.setattr(health_mod, "get_settings", lambda: fake)
    assert health() == {
        "postgres": "down",
        "redis": "down",
        "qdrant": "down",
        "memgraph": "down",
        "status": "degraded",
    }


def test_submit_failure_is_down(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def submit(self: Any, *args: Any, **kwargs: Any) -> None:
        raise RuntimeError("boom-secret")

    monkeypatch.setattr(health_mod.ThreadPoolExecutor, "submit", submit)
    with caplog.at_level(logging.DEBUG):
        result = health(_probes(_up, _up))
    assert result == {"postgres": "down", "redis": "down", "status": "degraded"}
    assert "boom-secret" not in str(result)
    assert "boom-secret" not in caplog.text
    for record in caplog.records:
        assert record.exc_info is None
        assert record.getMessage() == "health probe failed: orchestration RuntimeError"

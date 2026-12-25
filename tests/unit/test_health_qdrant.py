"""Qdrant health probe: up on 2xx, down on error, status or timeout; no URL in logs."""

from __future__ import annotations

import logging
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from core import health as health_mod
from core.health import PROBE_TIMEOUT_S, health

URL = "http://vec.internal:6333"


@pytest.fixture(autouse=True)
def _settings(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = SimpleNamespace(qdrant_url=URL + "/")
    monkeypatch.setattr(health_mod, "get_settings", lambda: fake)


def _answer(monkeypatch: pytest.MonkeyPatch, status: int) -> dict[str, Any]:
    seen: dict[str, Any] = {}

    def get(url: str, **kwargs: Any) -> httpx.Response:
        seen["url"] = url
        seen.update(kwargs)
        return httpx.Response(status, request=httpx.Request("GET", url))

    monkeypatch.setattr(health_mod.httpx, "get", get)
    return seen


def test_qdrant_up(monkeypatch: pytest.MonkeyPatch) -> None:
    seen = _answer(monkeypatch, 200)
    result = health({"qdrant": health_mod.probe_qdrant})
    assert result == {"qdrant": "up", "status": "ok"}
    assert seen["url"] == URL + "/readyz"
    assert seen["timeout"] == httpx.Timeout(PROBE_TIMEOUT_S)
    assert seen["follow_redirects"] is False


def test_qdrant_not_ready_is_down(monkeypatch: pytest.MonkeyPatch) -> None:
    _answer(monkeypatch, 503)
    result = health({"qdrant": health_mod.probe_qdrant})
    assert result == {"qdrant": "down", "status": "degraded"}


def test_qdrant_timeout_is_down(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def get(url: str, **kwargs: Any) -> None:
        raise httpx.ConnectTimeout(url)

    monkeypatch.setattr(health_mod.httpx, "get", get)
    with caplog.at_level(logging.DEBUG):
        result = health({"qdrant": health_mod.probe_qdrant})
    assert result == {"qdrant": "down", "status": "degraded"}
    assert "vec.internal" not in caplog.text
    assert "health probe failed: qdrant ConnectTimeout" in caplog.text


def test_default_probes_include_qdrant() -> None:
    assert set(health_mod._default_probes()) == {"postgres", "redis", "qdrant", "memgraph"}  # pyright: ignore[reportPrivateUsage]

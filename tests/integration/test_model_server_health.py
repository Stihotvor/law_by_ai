"""The embedding probe over a real socket: the fake server up, then stopped."""

from __future__ import annotations

import pytest
from fakes.embeddings import embedding_server

from core.health import health, probe_embedding

pytestmark = pytest.mark.integration


def test_probe_follows_the_server(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EMBEDDING_API_KEY", "")
    monkeypatch.setenv("MODEL_HOST_ALLOWLIST", "")
    monkeypatch.setenv("MODEL_CA_BUNDLE", "")
    with embedding_server(8) as server:
        monkeypatch.setenv("EMBEDDING_BASE_URL", server.base_url)
        assert health({"embedding": probe_embedding})["embedding"] == "up"
    assert health({"embedding": probe_embedding})["embedding"] == "down"

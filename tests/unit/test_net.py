"""Key transport rule (qdrant-store T1)."""

import pytest

from core.net import require_https_for_key


def test_key_over_http_to_remote_host() -> None:
    with pytest.raises(ValueError, match="API key needs https for a non-loopback host") as info:
        require_https_for_key("http://example.com", "s3cret")
    assert "example.com" not in str(info.value)
    assert "s3cret" not in str(info.value)


def test_key_over_http_to_loopback() -> None:
    assert require_https_for_key("http://127.0.0.1:6333", "s3cret") is None


def test_llm_config_keeps_its_behaviour() -> None:
    from core.llm.config import _check_key_transport
    from core.llm.errors import LLMConfigError

    with pytest.raises(LLMConfigError):
        _check_key_transport("http://example.com/v1", "k", "agent")


def test_qdrant_settings_defaults_and_bounds(monkeypatch: pytest.MonkeyPatch) -> None:
    from config.settings import Settings

    monkeypatch.setattr("config.settings.load_env", lambda *a, **k: None)
    monkeypatch.delenv("QDRANT_VECTOR_SIZE", raising=False)
    monkeypatch.delenv("QDRANT_TIMEOUT", raising=False)
    settings = Settings()
    assert settings.qdrant_vector_size == 1024
    assert settings.qdrant_timeout == 10.0
    monkeypatch.setenv("QDRANT_VECTOR_SIZE", "0")
    with pytest.raises(ValueError, match="QDRANT_VECTOR_SIZE must be at least 1"):
        _ = settings.qdrant_vector_size

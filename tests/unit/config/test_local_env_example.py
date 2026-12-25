"""The env example for a run outside Docker gives a usable local configuration."""

import os
from urllib.parse import urlsplit

import pytest
from dotenv import dotenv_values

from config.settings import ROOT_DIR, Settings

ENV_EXAMPLE = ROOT_DIR / "src" / "config" / ".env.example"


def test_local_env_example_works(monkeypatch: pytest.MonkeyPatch) -> None:
    """Local URLs use the app role and localhost; only the cookie placeholder fails."""
    values = dotenv_values(ENV_EXAMPLE)
    monkeypatch.setattr(os, "environ", dict(values))
    monkeypatch.setattr("config.settings.load_env", lambda: None)
    settings = Settings()

    postgres = urlsplit(settings.postgres_url)
    assert postgres.username == "lawbyai_app"
    assert postgres.hostname == "localhost"

    assert settings.redis_url == settings.celery_broker_url
    assert settings.redis_url == settings.celery_result_backend_url
    assert urlsplit(settings.redis_url).hostname == "localhost"

    raw = values["AUTH_COOKIE_KEY"] or ""
    assert len(raw) >= 32
    assert raw.startswith("change-me")
    with pytest.raises(ValueError, match="AUTH_COOKIE_KEY"):
        _ = settings.auth_cookie_key
    monkeypatch.setitem(os.environ, "AUTH_COOKIE_KEY", raw.removeprefix("change-me").ljust(32, "k"))
    assert settings.auth_cookie_key

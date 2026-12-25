"""The Documents search settings reach the app container and the env example."""

import re

import pytest
import yaml

from config.settings import ROOT_DIR, Settings

FIELDS = {
    "DOCUMENTS_SEARCH_THROTTLE_MAX_HITS": "documents_search_throttle_max_hits",
    "DOCUMENTS_SEARCH_THROTTLE_WINDOW_S": "documents_search_throttle_window_s",
    "DOCUMENTS_SEARCH_STATEMENT_TIMEOUT_MS": "documents_search_statement_timeout_ms",
}


@pytest.mark.parametrize("name", FIELDS)
def test_app_service_passes_the_setting_through(name: str) -> None:
    """A bare key passes the value from docker/.env and stays unset without one."""
    compose = yaml.safe_load((ROOT_DIR / "docker" / "docker-compose.yml").read_text())
    environment = compose["services"]["app"]["environment"]
    assert name in environment
    assert environment[name] is None


@pytest.mark.parametrize("name", FIELDS)
def test_env_example_shows_the_code_default(name: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("config.settings.load_env", lambda *a, **k: None)
    monkeypatch.delenv(name, raising=False)
    text = (ROOT_DIR / "docker" / ".env.example").read_text()
    match = re.search(rf"^# {name}=(\d+)$", text, re.MULTILINE)
    assert match
    assert int(match.group(1)) == getattr(Settings(), FIELDS[name])

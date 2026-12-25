import pytest

from config.settings import Settings

NAME = "FAILED_TASK_RETENTION_DAYS"


@pytest.fixture(autouse=True)
def clean(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("config.settings.load_env", lambda *a, **k: None)
    monkeypatch.delenv(NAME, raising=False)


def test_default_is_30() -> None:
    assert Settings().failed_task_retention_days == 30


@pytest.mark.parametrize("value", ["30", "3650", "100"])
def test_valid_values(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv(NAME, value)
    assert Settings().failed_task_retention_days == int(value)


@pytest.mark.parametrize("value", ["29", "3651", "abc", "1.5"])
def test_bad_values_raise(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv(NAME, value)
    with pytest.raises(ValueError, match=NAME):
        _ = Settings().failed_task_retention_days

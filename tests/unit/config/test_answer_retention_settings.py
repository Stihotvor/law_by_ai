import pytest

from config.settings import Settings

NAME = "ANSWER_RETENTION_DAYS"


@pytest.fixture
def clean(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    monkeypatch.setattr("config.settings.load_env", lambda *a, **k: None)
    monkeypatch.delenv(NAME, raising=False)
    return monkeypatch


def test_default_is_90(clean: pytest.MonkeyPatch) -> None:
    assert Settings().answer_retention_days == 90


def test_empty_value_gives_default(clean: pytest.MonkeyPatch) -> None:
    clean.setenv(NAME, "")
    assert Settings().answer_retention_days == 90


@pytest.mark.parametrize("value", ["30", "365", "3650"])
def test_accepts_the_range(clean: pytest.MonkeyPatch, value: str) -> None:
    clean.setenv(NAME, value)
    assert Settings().answer_retention_days == int(value)


@pytest.mark.parametrize("value", ["29", "3651", "0", "-5", "abc", "1.5"])
def test_rejects_bad_values(clean: pytest.MonkeyPatch, value: str) -> None:
    clean.setenv(NAME, value)
    with pytest.raises(ValueError, match=NAME):
        _ = Settings().answer_retention_days

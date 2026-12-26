"""``pack_document_versions`` with a real Git repository on disk."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from config.settings import get_settings
from storage.git_versions import GitVersionRepository
from tasks import versions  # noqa: F401  # registers the task
from tasks.celery_app import PACK_VERSIONS, app

pytestmark = pytest.mark.integration

NOW = datetime(2026, 1, 1, tzinfo=UTC)


@pytest.fixture
def path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("DOCUMENT_VERSIONS_PATH", str(tmp_path / "versions"))
    get_settings.cache_clear()
    return tmp_path / "versions"


def test_the_task_packs_the_configured_repository(path: Path) -> None:
    repository = GitVersionRepository(path)
    old = repository.commit("1", 1, "old\n", parent=None, created_at=NOW)
    new = repository.commit("1", 2, "new\n", parent=old, created_at=NOW)
    before = repository.diff(old, new)

    assert app.tasks[PACK_VERSIONS].apply().get() is True

    assert list((path / "objects").glob("??/*")) == []
    assert repository.diff(old, new) == before

"""The store of the pages has the version repository from the settings."""

from __future__ import annotations

from pathlib import Path

import pytest

from storage.git_versions import GitVersionRepository
from ui.components import auth


def test_store_reads_versions_from_the_settings_path(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("DOCUMENT_VERSIONS_PATH", str(tmp_path))
    auth._store.clear()
    try:
        repository = auth.get_store()._version_repository
    finally:
        auth._store.clear()
    assert isinstance(repository, GitVersionRepository)
    assert repository._path == tmp_path

"""``pack_document_versions`` with a real Git repository on disk."""

from __future__ import annotations

import fcntl
import os
from datetime import UTC, datetime
from pathlib import Path

import pytest

from config.settings import get_settings
from core.document_versions import VersionStoreError
from storage.git_versions import GitVersionRepository
from tasks import versions  # noqa: F401  # registers the task
from tasks.celery_app import PACK_VERSIONS, app

pytestmark = pytest.mark.integration

NOW = datetime(2026, 1, 1, tzinfo=UTC)


def _fill(repository: GitVersionRepository, documents: int = 5) -> list[tuple[str, str]]:
    """Two versions of each document; return the commit pairs."""
    pairs = []
    for n in range(documents):
        old = repository.commit(str(n), 1, f"text {n}\n", parent=None, created_at=NOW)
        new = repository.commit(str(n), 2, f"new {n}\n", parent=old, created_at=NOW)
        pairs.append((old, new))
    return pairs


def _loose(path: Path) -> int:
    return sum(1 for f in (path / "objects").glob("??/*") if f.is_file())


@pytest.fixture
def path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("DOCUMENT_VERSIONS_PATH", str(tmp_path / "versions"))
    get_settings.cache_clear()
    return tmp_path / "versions"


def test_packing_keeps_every_version(path: Path) -> None:
    repository = GitVersionRepository(path)
    pairs = _fill(repository)
    # A commit that no branch holds, as after a failed database transaction.
    orphan = repository.commit("0", 3, "orphan\n", parent=pairs[0][1], created_at=NOW)
    last = repository.commit("0", 3, "kept\n", parent=pairs[0][1], created_at=NOW)
    before = [repository.diff(old, new) for old, new in pairs]

    assert app.tasks[PACK_VERSIONS].apply().get() is True

    assert _loose(path) == 3  # only the commit, tree and blob of the orphan
    assert [repository.diff(old, new) for old, new in pairs] == before
    assert "orphan" in repository.diff(last, orphan)[0]
    assert repository.commit("1", 3, "after\n", parent=pairs[1][1], created_at=NOW)


def test_no_repository_is_nothing_to_do(path: Path) -> None:
    assert app.tasks[PACK_VERSIONS].apply().get() is False
    assert not path.exists()


def test_a_second_run_does_not_pack(path: Path) -> None:
    _fill(GitVersionRepository(path), 1)
    lock = os.open(path / "pack.lock", os.O_RDWR | os.O_CREAT)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        assert GitVersionRepository(path).pack() is False
    finally:
        os.close(lock)
    assert _loose(path) > 0


def test_a_stopped_run_leaves_a_readable_repository(path: Path) -> None:
    repository = GitVersionRepository(path)
    [(old, new)] = _fill(repository, 1)
    stale = path / "objects" / "pack" / "tmp_pack_stale"
    stale.write_bytes(b"x")
    os.utime(stale, (0, 0))

    with pytest.raises(VersionStoreError):
        repository.pack(timeout_s=0.000001)

    assert "new 0" in repository.diff(old, new)[0]
    assert repository.pack() is True
    assert not stale.exists()

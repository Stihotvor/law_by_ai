"""``GitVersionRepository`` with the real ``git`` program in a temporary directory."""

from __future__ import annotations

import subprocess
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

import pytest

from core.document_versions import VersionStoreError
from storage import git_versions
from storage.git_versions import GitVersionRepository

WHEN = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)


@pytest.fixture
def path(tmp_path: Path) -> Path:
    return tmp_path / "versions"


@pytest.fixture
def repo(path: Path) -> GitVersionRepository:
    return GitVersionRepository(path)


def _git(path: Path, *args: str) -> str:
    done = subprocess.run(  # noqa: S603
        ["git", f"--git-dir={path}", *args],  # noqa: S607
        capture_output=True,
        check=True,
    )
    return done.stdout.decode()


def _commit(repo: GitVersionRepository, text: str, number: int = 1, parent: str | None = None):
    return repo.commit("doc-1", number, text, parent=parent, created_at=WHEN)


@pytest.mark.parametrize("text", ["Art. 1. Żółć\n", "no newline", "", "\r\n  a\r\n", "-----"])
def test_a_commit_holds_the_exact_text(repo: GitVersionRepository, path: Path, text: str) -> None:
    commit = _commit(repo, text)

    assert _git(path, "show", f"{commit}:document.txt") == text
    log = _git(path, "log", "-1", "--format=%an|%at|%s", commit).strip()
    assert log == f"law-by-ai|{int(WHEN.timestamp())}|doc-1 version 1"


def test_versions_of_a_document_form_one_branch(repo: GitVersionRepository, path: Path) -> None:
    first = _commit(repo, "a")
    second = _commit(repo, "b", 2, first)
    other = repo.commit("--upload-pack=x/../", 1, "c", parent=None, created_at=WHEN)

    heads = _git(path, "for-each-ref", "--format=%(objectname)").split()
    assert sorted(heads) == sorted([second, other])
    assert _git(path, "rev-list", second).split() == [second, first]


def test_a_commit_that_the_database_lost_is_not_a_parent(
    repo: GitVersionRepository, path: Path
) -> None:
    first = _commit(repo, "a")
    lost = _commit(repo, "lost", 2, first)

    second = _commit(repo, "b", 2, first)

    assert lost not in _git(path, "rev-list", "--all").split()
    assert _git(path, "rev-list", second).split() == [second, first]


def test_a_missing_parent_does_not_stop_a_new_version(
    repo: GitVersionRepository, path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    commit = _commit(repo, "b", 2, "0" * 40)

    assert _git(path, "rev-list", commit).split() == [commit]
    assert "stored alone" in caplog.text


def test_diff_shows_hunks_only(repo: GitVersionRepository) -> None:
    first = _commit(repo, "Art. 1. Stary\nArt. 2.")
    second = _commit(repo, "Art. 1. Nowy\nArt. 2.", 2, first)

    text, truncated = repo.diff(first, second)

    assert text == "@@ -1,2 +1,2 @@\n-Art. 1. Stary\n+Art. 1. Nowy\n Art. 2."
    assert truncated is False


def test_diff_hides_a_change_in_the_number_of_spaces(repo: GitVersionRepository) -> None:
    first = _commit(repo, "a  b\nc\n")
    second = _commit(repo, "a b\nd\n", 2, first)

    assert repo.diff(first, second)[0] == "@@ -1,2 +1,2 @@\n a b\n-c\n+d"
    assert repo.diff(first, first) == ("", False)


def test_a_long_diff_is_cut_at_a_line(path: Path) -> None:
    repo = GitVersionRepository(path, max_diff_bytes=400)
    first = _commit(repo, "")
    second = _commit(repo, "ż line\n" * 100_000, 2, first)

    text, truncated = repo.diff(first, second)

    assert truncated is True
    assert len(text.encode()) <= 400
    assert set(text.split("\n")[1:]) == {"+ż line"}


def test_an_unknown_commit_gives_an_error_without_the_path(
    repo: GitVersionRepository, path: Path
) -> None:
    first = _commit(repo, "a")

    with pytest.raises(VersionStoreError, match="git diff failed: exit code") as caught:
        repo.diff(first, "0" * 40)

    assert str(path) not in str(caught.value)


def test_a_missing_git_program_gives_an_error(
    repo: GitVersionRepository, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("PATH", str(tmp_path))

    with pytest.raises(VersionStoreError, match="git init failed: FileNotFoundError"):
        _commit(repo, "a")
    with pytest.raises(VersionStoreError, match="git diff failed: FileNotFoundError"):
        repo.diff("0" * 40, "1" * 40)


def test_a_directory_that_cannot_be_made_gives_an_error(tmp_path: Path) -> None:
    (tmp_path / "file").write_text("x")

    with pytest.raises(VersionStoreError, match="git init failed: NotADirectoryError"):
        _commit(GitVersionRepository(tmp_path / "file" / "versions"), "a")


def test_a_command_over_the_time_limit_gives_an_error(
    path: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    slow = tmp_path / "git"
    slow.write_text("#!/bin/sh\nexec /bin/sleep 20\n")
    slow.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path))
    repo = GitVersionRepository(path, timeout_s=0.2)

    with pytest.raises(VersionStoreError, match="TimeoutExpired"):
        _commit(repo, "a")
    with pytest.raises(VersionStoreError, match="git diff failed: exit code"):
        repo.diff("0" * 40, "1" * 40)


def test_git_gets_no_app_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LAWBYAI_APP_PASSWORD", "secret")
    monkeypatch.setenv("GIT_DIR", "/elsewhere")

    assert not {"LAWBYAI_APP_PASSWORD", "GIT_DIR"} & set(GitVersionRepository._env())


def test_parallel_first_commits_make_one_repository(path: Path) -> None:
    def work(n: int) -> str:
        repo = GitVersionRepository(path)
        return repo.commit(f"doc-{n}", 1, str(n), parent=None, created_at=WHEN)

    with ThreadPoolExecutor(max_workers=8) as pool:
        commits = list(pool.map(work, range(16)))

    assert sorted(_git(path, "for-each-ref", "--format=%(objectname)").split()) == sorted(commits)


def test_a_repository_made_by_another_worker_is_kept(
    path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The other worker finishes while this one waits for the lock."""
    first = _commit(GitVersionRepository(path), "a")
    seen = iter([False, True])
    monkeypatch.setattr(git_versions.Path, "exists", lambda _self: next(seen))

    second = _commit(GitVersionRepository(path), "b", 2, first)

    assert _git(path, "rev-list", second).split() == [second, first]


def test_an_unfinished_repository_is_completed(path: Path) -> None:
    """A worker that stops during ``git init`` can leave HEAD without the rest."""
    path.mkdir()
    (path / "HEAD").write_text("ref: refs/heads/main\n")

    commit = _commit(GitVersionRepository(path), "a")

    assert _git(path, "show", f"{commit}:document.txt") == "a"


def test_a_failed_parent_check_stops_the_commit(
    repo: GitVersionRepository, path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only a parent that is known to be missing may be left out."""
    first = _commit(repo, "a")
    run = subprocess.run

    def slow_check(command: list[str], **kwargs: object) -> object:
        if "cat-file" in command:
            raise subprocess.TimeoutExpired(command, 1)
        return run(command, **kwargs)  # type: ignore[call-overload]

    monkeypatch.setattr(git_versions.subprocess, "run", slow_check)
    with pytest.raises(VersionStoreError, match="git cat-file failed: TimeoutExpired"):
        _commit(repo, "b", 2, first)
    monkeypatch.undo()

    assert _git(path, "for-each-ref", "--format=%(objectname)").split() == [first]

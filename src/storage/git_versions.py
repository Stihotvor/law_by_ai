"""Git repository of document versions (ADR-0007), driven by the ``git`` program.

One bare repository. Each document has its own branch, ``documents/<sha256 of the id>``,
with one file, ``document.txt``. A version is one commit. No working tree exists, so
writers of different documents never wait for each other. The caller serializes the
writers of one document (the store holds the row lock).

The database decides which versions exist. A commit whose database transaction failed
stays in the repository unused; the next version starts again from the parent that the
database knows.
"""

from __future__ import annotations

import fcntl
import hashlib
import logging
import os
import subprocess  # nosec B404
import threading
from datetime import datetime
from pathlib import Path

from core.document_versions import VersionStoreError

_log = logging.getLogger(__name__)

FILE_NAME = "document.txt"
# Written after ``git init`` ends. HEAD alone can belong to an unfinished repository.
_READY = "law-by-ai-ready"
# Seconds for one git command. A text has at most 5,000,000 characters, so a longer run hangs.
COMMAND_TIMEOUT_S = 30.0
# Largest diff returned, in bytes; bounds the memory of the app container (256 MB).
MAX_DIFF_BYTES = 1_000_000
_NO_NEWLINE = "\\ No newline at end of file"
_IDENTITY = {
    "GIT_AUTHOR_NAME": "law-by-ai",
    "GIT_AUTHOR_EMAIL": "versions@law-by-ai.invalid",
    "GIT_COMMITTER_NAME": "law-by-ai",
    "GIT_COMMITTER_EMAIL": "versions@law-by-ai.invalid",
}


def _branch(document_id: str) -> str:
    """Branch of a document. The hash makes any id a valid ref name."""
    return f"refs/heads/documents/{hashlib.sha256(document_id.encode()).hexdigest()}"


def _hunks(raw: bytes, truncated: bool) -> str:
    """Drop the file header, the no-newline notes and, after a cut, the last partial line."""
    lines = raw.decode("utf-8", errors="replace").split("\n")
    if truncated:
        lines = lines[:-1]
    start = next((i for i, line in enumerate(lines) if line.startswith("@@")), len(lines))
    return "\n".join(line for line in lines[start:] if line != _NO_NEWLINE).rstrip("\n")


class GitVersionRepository:
    """Version repository in the directory *path*. The first commit creates it."""

    def __init__(
        self,
        path: Path,
        *,
        timeout_s: float = COMMAND_TIMEOUT_S,
        max_diff_bytes: int = MAX_DIFF_BYTES,
    ) -> None:
        self._path = path
        self._timeout_s = timeout_s
        self._max_diff_bytes = max_diff_bytes

    def commit(
        self, document_id: str, number: int, text: str, *, parent: str | None, created_at: datetime
    ) -> str:
        """Store *text* as a commit on the branch of the document; return the commit id.

        A *parent* that the repository does not have (a lost volume) is logged and left
        out, so a new version can still be stored.
        """
        self._ensure_repository()
        blob = self._run("hash-object", "-w", "--stdin", data=text.encode())
        tree = self._run("mktree", data=f"100644 blob {blob}\t{FILE_NAME}\n".encode())
        parents = [] if parent is None or not self._has_commit(parent) else ["-p", parent]
        date = f"@{int(created_at.timestamp())} +0000"
        commit_id = self._run(
            "commit-tree",
            tree,
            *parents,
            "-m",
            f"{document_id} version {number}",
            env={"GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date},
        )
        self._run("update-ref", _branch(document_id), commit_id)
        return commit_id

    def diff(self, old_commit: str, new_commit: str) -> tuple[str, bool]:
        """Return the hunks between two commits and whether they were cut at the limit.

        A change in the number of spaces is not shown, as in ``core.content_hash``.
        """
        command = self._command(
            "diff", "--no-color", "--no-ext-diff", "--no-textconv", "--text", "--unified=3",
            "--ignore-space-change", old_commit, new_commit, "--", FILE_NAME,
        )  # fmt: skip
        limit = self._max_diff_bytes
        try:
            with subprocess.Popen(  # noqa: S603  # nosec B603
                command,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                env=self._env(),
            ) as process:
                timer = threading.Timer(self._timeout_s, process.kill)
                timer.start()
                try:
                    raw = process.stdout.read(limit + 1) if process.stdout else b""
                    truncated = len(raw) > limit
                    if truncated:
                        process.kill()
                    code = process.wait()
                finally:
                    timer.cancel()
        except OSError as exc:
            raise VersionStoreError(f"git diff failed: {type(exc).__name__}") from None
        if code != 0 and not truncated:
            raise VersionStoreError(f"git diff failed: exit code {code}")
        return _hunks(raw[:limit], truncated), truncated

    def _ensure_repository(self) -> None:
        """Create the bare repository once, also when two workers start together."""
        ready = self._path / _READY
        if ready.exists():
            return
        try:
            self._path.mkdir(parents=True, exist_ok=True)
            directory = os.open(self._path, os.O_RDONLY)
        except OSError as exc:
            raise VersionStoreError(f"git init failed: {type(exc).__name__}") from None
        try:
            fcntl.flock(directory, fcntl.LOCK_EX)
            if not ready.exists():
                self._run("init", "--bare", "--quiet", str(self._path))  # safe to repeat
                ready.touch()
        except OSError as exc:
            raise VersionStoreError(f"git init failed: {type(exc).__name__}") from None
        finally:
            os.close(directory)  # also releases the lock

    def _has_commit(self, commit_id: str) -> bool:
        """Whether the commit exists. A failed check raises: it does not mean "missing"."""
        found = self._run("cat-file", "--batch-check", data=f"{commit_id}^{{commit}}\n".encode())
        if found.endswith(" missing"):
            _log.warning("version repository has no commit %s: version stored alone", commit_id)
            return False
        return True

    def _command(self, *args: str) -> list[str]:
        return ["git", f"--git-dir={self._path}", "-c", "core.hooksPath=/dev/null", *args]

    @staticmethod
    def _env(extra: dict[str, str] | None = None) -> dict[str, str]:
        """Environment of git: no user or system config, no prompt, no app secrets."""
        return {
            "PATH": os.environ.get("PATH", os.defpath),
            "LC_ALL": "C",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_TERMINAL_PROMPT": "0",
            **_IDENTITY,
            **(extra or {}),
        }

    def _run(self, *args: str, data: bytes = b"", env: dict[str, str] | None = None) -> str:
        """Run one git command; return its trimmed output or raise ``VersionStoreError``."""
        try:
            done = subprocess.run(  # noqa: S603  # nosec B603
                self._command(*args),
                input=data,
                capture_output=True,
                check=True,
                timeout=self._timeout_s,
                env=self._env(env),
            )
        except subprocess.CalledProcessError as exc:
            raise VersionStoreError(f"git {args[0]} failed: exit code {exc.returncode}") from None
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise VersionStoreError(f"git {args[0]} failed: {type(exc).__name__}") from None
        return done.stdout.decode().strip()

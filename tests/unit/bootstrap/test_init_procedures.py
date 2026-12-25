"""Unit tests for the init ``procedures`` step (in-memory repository)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from factories.bootstrap import FakeBucket, FakeSettings
from sqlalchemy.exc import OperationalError

from bootstrap import init_stack
from bootstrap.init_stack import PROCEDURES_DIR, run
from core.procedures import ProcedureStoreError

from .fakes import SeedStore

DOCKERFILE = Path(__file__).resolve().parents[3] / "docker" / "Dockerfile"
STEP_TEXT = "Get the form"


def go(store: SeedStore, directory: Path | None = PROCEDURES_DIR) -> int:
    """Run init with fakes and the given seed directory."""
    return run(
        FakeSettings(),
        store,
        FakeBucket(),
        revision=store.current_revision,
        upgrade=store.upgrade,
        sleep=lambda _: None,
        procedures_dir=directory,
    )


def seed_copy(tmp_path: Path) -> Path:
    """Copy the 3 seed files into a temp folder."""
    for f in PROCEDURES_DIR.glob("*.yaml"):
        (tmp_path / f.name).write_text(f.read_text(encoding="utf-8"), encoding="utf-8")
    return tmp_path


def test_first_run_creates_procedures(caplog: pytest.LogCaptureFixture) -> None:
    store = SeedStore()
    assert go(store) == 0
    assert "step=procedures skipped=0" in caplog.messages
    assert "step=procedures result=created" in caplog.messages
    assert set(store.procedures.procedures) == {"pesel", "residence-card", "tax-id"}


def test_second_run_adds_no_revision(caplog: pytest.LogCaptureFixture) -> None:
    store = SeedStore()
    go(store)
    caplog.clear()
    assert go(store) == 0
    assert "step=procedures result=exists" in caplog.messages
    assert all(len(h) == 1 for h in store.procedures.revisions.values())


def test_partial_existing_rows(caplog: pytest.LogCaptureFixture, tmp_path: Path) -> None:
    store = SeedStore()
    directory = seed_copy(tmp_path)
    only = tmp_path / "only"
    only.mkdir()
    (only / "pesel.yaml").write_text((directory / "pesel.yaml").read_text(encoding="utf-8"))
    go(store, only)
    caplog.clear()
    assert go(store, directory) == 0
    assert "step=procedures result=created" in caplog.messages
    assert len(store.procedures.procedures) == 3


def test_changed_file_makes_revision_two(caplog: pytest.LogCaptureFixture, tmp_path: Path) -> None:
    store = SeedStore()
    directory = seed_copy(tmp_path)
    go(store, directory)
    path = directory / "pesel.yaml"
    path.write_text(path.read_text(encoding="utf-8").replace("title: ", "title: New ", 1))
    caplog.clear()
    assert go(store, directory) == 0
    assert "step=procedures result=created" in caplog.messages
    assert store.procedures.revisions["pesel"][0].revision == 2


def test_admin_upload_is_skipped(caplog: pytest.LogCaptureFixture, tmp_path: Path) -> None:
    store = SeedStore()
    directory = seed_copy(tmp_path)
    go(store, directory)
    pesel = store.procedures.procedures["pesel"]
    store.procedures.save(pesel.model_copy(update={"title": "Admin"}), "admin@example.com")
    caplog.clear()
    assert go(store, directory) == 0
    assert store.procedures.revisions["pesel"][0].revision == 2
    assert "step=procedures skipped=1" in caplog.messages
    assert not any("pesel" in m for m in caplog.messages if "procedures" in m)


def test_missing_directory(caplog: pytest.LogCaptureFixture, tmp_path: Path) -> None:
    assert go(SeedStore(), tmp_path / "missing") == 4
    assert "step=procedures result=failed error=SeedError" in caplog.messages
    assert not any(STEP_TEXT in m for m in caplog.messages)


def test_no_yaml_files(tmp_path: Path) -> None:
    assert go(SeedStore(), tmp_path) == 4


def test_invalid_file_writes_nothing(tmp_path: Path) -> None:
    store = SeedStore()
    directory = seed_copy(tmp_path)
    (directory / "pesel.yaml").write_text("slug: [", encoding="utf-8")
    assert go(store, directory) == 4
    assert store.procedures.procedures == {}


def test_store_error_exits_four(caplog: pytest.LogCaptureFixture) -> None:
    store = SeedStore()
    store.procedures.error = ProcedureStoreError("db")
    assert go(store) == 4
    assert "step=procedures result=failed error=SeedError" in caplog.messages


def test_postgres_down_in_earlier_step(caplog: pytest.LogCaptureFixture) -> None:
    store = SeedStore(fail={"upgrade": OperationalError("x", {}, Exception("down"))})
    assert go(store) == 3
    assert not any("step=procedures" in m for m in caplog.messages)
    assert store.calls.count("upgrade") == init_stack.TRIES


def test_default_directory_is_procedures_dir(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[Path] = []

    def fake(store: object, directory: Path) -> str:
        seen.append(directory)
        return "exists"

    monkeypatch.setattr(init_stack, "ensure_procedures", fake)
    assert go(SeedStore(), None) == 0
    assert seen == [PROCEDURES_DIR]


def test_qa_010_failure_mid_seed_then_rerun_completes(tmp_path: Path) -> None:
    store = SeedStore()
    directory = seed_copy(tmp_path)
    repo = store.procedures
    real_save = repo.save
    calls: list[str] = []

    def flaky(procedure, actor, *, only_if_owner: bool = False, approved: bool = False):  # type: ignore[no-untyped-def]
        calls.append(procedure.slug)
        if len(calls) == 2:
            raise ProcedureStoreError("db")
        return real_save(procedure, actor, only_if_owner=only_if_owner, approved=approved)

    repo.save = flaky  # type: ignore[method-assign]
    assert go(store, directory) == 4
    assert len(repo.procedures) == 1
    repo.save = real_save  # type: ignore[method-assign]
    assert go(store, directory) == 0
    assert set(repo.procedures) == {"pesel", "residence-card", "tax-id"}
    assert all(len(h) == 1 for h in repo.revisions.values())
    assert all(h[0].state == "approved" for h in repo.revisions.values())


def test_qa_011_log_holds_no_note_or_url(caplog: pytest.LogCaptureFixture, tmp_path: Path) -> None:
    directory = seed_copy(tmp_path)
    path = directory / "pesel.yaml"
    path.write_text(
        path.read_text(encoding="utf-8").replace(
            "verify_with_office: ", "verify_with_office: SECRET-NOTE-123 ", 1
        ),
        encoding="utf-8",
    )
    store = SeedStore()
    store.procedures.error = ProcedureStoreError("SECRET-NOTE-123 https://x.example/y")
    assert go(store, directory) == 4
    text = " ".join(r.getMessage() for r in caplog.records)
    assert "SECRET-NOTE-123" not in text
    assert "http" not in text


def test_qa_012_seed_folder_has_three_yaml_files() -> None:
    assert len(list(PROCEDURES_DIR.glob("*.yaml"))) == 3


def test_image_copies_procedures_in_runtime_stage() -> None:
    stages = re.split(r"(?im)^FROM\s", DOCKERFILE.read_text(encoding="utf-8"))
    runtime = next(s for s in stages if re.match(r"\S+\s+AS\s+runtime\b", s, re.I))
    assert "COPY --chown=appuser:appuser data/procedures /app/data/procedures" in runtime

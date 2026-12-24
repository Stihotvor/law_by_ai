"""Seed files and the seed logic of scripts/seed_db.py.

No network and no database: the service runs on an in-memory repository.
"""

import importlib
import importlib.util
import logging
import re
from datetime import UTC, date, datetime
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from fakes.procedures import RepositoryStub
from procedure_owner_cases import CALLER, CASES, OwnerCase

from core.procedures import (
    ImportResult,
    Procedure,
    ProcedureService,
    ProcedureStoreError,
    ProcedureSummary,
    parse_procedure_yaml,
)
from core.procedures.models import RevisionInfo, RevisionState
from core.security import PrincipalRequiredError

ROOT = Path(__file__).resolve().parents[4]
DATA_DIR = ROOT / "data" / "procedures"
SCRIPT = ROOT / "scripts" / "seed_db.py"
DOC = ROOT / "docs" / "migrations.md"
SEED_HEADING = "## Seed the procedures"
seed_module = importlib.import_module("core.procedures.seed")
TODAY = date(2026, 11, 27)

STEP = """\
  - key: get-form
    text: Get the form.
    source_url: "{url}"
    last_checked: 2026-11-01
    verify_with_office: Ask the office if the form is current.
"""


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("seed_db", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _yaml(slug: str, url: str = "https://example.gov.pl/form") -> str:
    head = f"schema_version: 1\nslug: {slug}\ntitle: Title of {slug}\nsteps:\n"
    return head + STEP.format(url=url)


class FakeRepository(RepositoryStub):
    """In-memory port double: records saves and keeps revisions per slug (newest first)."""

    def __init__(self) -> None:
        self.saved: list[tuple[Procedure, str]] = []
        self.revisions: dict[str, list[RevisionInfo]] = {}
        self.texts: dict[str, Procedure] = {}
        self.contents: dict[str, dict[str, Any]] = {}
        self.error: Exception | None = None

    def preload(self, slug: str, actor: str, content: dict[str, Any] | None = None) -> None:
        info = RevisionInfo(
            revision=1,
            actor=actor,
            created_at=datetime(2026, 1, 1, tzinfo=UTC),
            state=RevisionState.APPROVED,
        )
        self.revisions[slug] = [info]
        if content is not None:
            self.contents[slug] = content

    def save(
        self,
        procedure: Procedure,
        actor: str,
        *,
        only_if_owner: bool = False,
        approved: bool = False,
    ) -> ImportResult:
        """Model the owner rule: with the flag, another newest actor means a skip."""
        if self.error is not None:
            raise self.error
        slug = procedure.slug
        history = self.revisions.get(slug, [])
        if only_if_owner and history and history[0].actor != actor:
            skipped = history[0].revision
            return ImportResult(
                slug=slug, revision=skipped, state=history[0].state, changed=False, skipped=True
            )
        content = procedure.model_dump(mode="json", exclude={"revision"})
        if self.contents.get(slug) == content:
            return ImportResult(
                slug=slug, revision=history[0].revision, state=history[0].state, changed=False
            )
        self.saved.append((procedure, actor))
        self.texts[slug] = procedure
        self.contents[slug] = content
        number = len(history) + 1
        state = RevisionState.APPROVED if approved else RevisionState.DRAFT
        info = RevisionInfo(revision=number, actor=actor, created_at=datetime.now(UTC), state=state)
        self.revisions.setdefault(slug, []).insert(0, info)
        return ImportResult(slug=slug, revision=number, state=state, changed=True)

    def list_revisions(self, slug: str, limit: int) -> list[RevisionInfo]:
        return list(self.revisions.get(slug, []))[:limit]

    def get(self, slug: str) -> Procedure | None:
        return self.texts.get(slug)

    def list(self) -> list[ProcedureSummary]:
        return []


def _service(repo: FakeRepository) -> ProcedureService:
    return ProcedureService(repo, today=lambda: TODAY)


# --- the seed files -----------------------------------------------------------------


def test_exactly_three_seed_files() -> None:
    """Scenario: exactly three seed files."""
    files = sorted(DATA_DIR.glob("*.yaml"))
    assert len(files) == 3
    slugs = {parse_procedure_yaml(f.read_text(encoding="utf-8"), TODAY).slug for f in files}
    assert slugs == {"pesel", "residence-card", "tax-id"}


@pytest.mark.parametrize("name", ["pesel.yaml", "residence-card.yaml", "tax-id.yaml"])
def test_seed_content_is_complete(name: str) -> None:
    """Scenario: seed content is complete."""
    path = DATA_DIR / name
    procedure = parse_procedure_yaml(path.read_text(encoding="utf-8"), TODAY, source=name)
    assert procedure.slug == path.stem
    assert len(procedure.steps) >= 3
    for step in procedure.steps:
        assert step.source_url.startswith("https://")
        assert step.verify_with_office.strip()


# --- seed() -------------------------------------------------------------------------


def test_seed_imports_every_file_as_system_seed() -> None:
    repo = FakeRepository()
    report = _load().seed(DATA_DIR, _service(repo), TODAY)
    assert [r.slug for r in report.results] == ["pesel", "residence-card", "tax-id"]
    assert {actor for _, actor in repo.saved} == {"system:seed"}


def test_seed_restores_the_principal() -> None:
    _load().seed(DATA_DIR, _service(FakeRepository()), TODAY)
    with pytest.raises(PrincipalRequiredError):
        _service(FakeRepository()).import_procedure(_yaml("pesel"))


def test_bad_seed_file_writes_nothing(tmp_path: Path) -> None:
    """Scenario: bad seed file."""
    (tmp_path / "a-good.yaml").write_text(_yaml("a-good"), encoding="utf-8")
    (tmp_path / "b-bad.yaml").write_text(_yaml("b-bad", url=""), encoding="utf-8")
    repo = FakeRepository()
    module = _load()
    with pytest.raises(module.SeedError) as info:
        module.seed(tmp_path, _service(repo), TODAY)
    assert "b-bad.yaml" in str(info.value)
    assert "a-good.yaml" not in str(info.value)
    assert repo.saved == []


def _yaml_steps(slug: str, count: int = 1, key: str = "get-form", text: str = "Get it.") -> str:
    head = f"schema_version: 1\nslug: {slug}\ntitle: Title of {slug}\nsteps:\n"
    step = STEP.replace("get-form", "{key}").replace("Get the form.", "{text}")
    body = ""
    for i in range(count):
        body += step.format(
            url="https://example.gov.pl/form", key=f"{key}-{i}" if count > 1 else key, text=text
        )
    return head + body


@pytest.mark.parametrize(
    ("kwargs", "reason"),
    [
        ({"count": 101}, "too many steps"),
        ({"text": "x" * 4001}, "step text is too long"),
        ({"key": "k" * 65}, "step key is too long"),
    ],
)
def test_file_over_a_cap_writes_nothing(
    tmp_path: Path, kwargs: dict[str, Any], reason: str
) -> None:
    (tmp_path / "a-good.yaml").write_text(_yaml("a-good"), encoding="utf-8")
    (tmp_path / "b-big.yaml").write_text(_yaml_steps("b-big", **kwargs), encoding="utf-8")
    repo = FakeRepository()
    module = _load()
    with pytest.raises(module.SeedError) as info:
        module.seed(tmp_path, _service(repo), TODAY)
    assert "b-big.yaml" in str(info.value)
    assert reason in str(info.value)
    assert "a-good.yaml" not in str(info.value)
    assert repo.saved == []


def test_every_bad_file_is_named(tmp_path: Path) -> None:
    (tmp_path / "one.yaml").write_text("slug: [", encoding="utf-8")
    (tmp_path / "two.yaml").write_text(_yaml("two", url="http://x.pl"), encoding="utf-8")
    module = _load()
    with pytest.raises(module.SeedError) as info:
        module.seed(tmp_path, _service(FakeRepository()), TODAY)
    assert "one.yaml" in str(info.value)
    assert "two.yaml" in str(info.value)


def test_duplicate_slug_stops_before_any_write(tmp_path: Path) -> None:
    """Scenario: duplicate slug."""
    (tmp_path / "first.yaml").write_text(_yaml("pesel"), encoding="utf-8")
    (tmp_path / "second.yaml").write_text(_yaml("pesel"), encoding="utf-8")
    repo = FakeRepository()
    module = _load()
    with pytest.raises(module.SeedError) as info:
        module.seed(tmp_path, _service(repo), TODAY)
    assert "first.yaml" in str(info.value)
    assert "second.yaml" in str(info.value)
    assert repo.saved == []


def test_qa_014_unknown_key_in_seed_file_names_the_file(tmp_path: Path) -> None:
    (tmp_path / "extra.yaml").write_text(_yaml("extra") + "priority: 1\n", encoding="utf-8")
    repo = FakeRepository()
    module = _load()
    with pytest.raises(module.SeedError) as info:
        module.seed(tmp_path, _service(repo), TODAY)
    assert "extra.yaml" in str(info.value)
    assert repo.saved == []


def test_qa_013_malformed_seed_file_names_the_file(tmp_path: Path) -> None:
    (tmp_path / "broken.yaml").write_text("slug: [unclosed", encoding="utf-8")
    module = _load()
    with pytest.raises(module.SeedError) as info:
        module.seed(tmp_path, _service(FakeRepository()), TODAY)
    assert "broken.yaml" in str(info.value)


def test_empty_directory_is_an_error(tmp_path: Path) -> None:
    module = _load()
    with pytest.raises(module.SeedError):
        module.seed(tmp_path, _service(FakeRepository()), TODAY)


def test_check_uses_the_given_today(tmp_path: Path) -> None:
    """The check and the import share one ``today``: the check does not read the clock."""
    (tmp_path / "early.yaml").write_text(_yaml("early"), encoding="utf-8")
    repo = FakeRepository()
    module = _load()
    with pytest.raises(module.SeedError) as info:
        module.seed(tmp_path, _service(repo), date(2026, 10, 1))
    assert "early.yaml" in str(info.value)
    assert repo.saved == []


def test_unreadable_file_is_named_in_the_check(tmp_path: Path) -> None:
    (tmp_path / "folder.yaml").mkdir()
    (tmp_path / "latin.yaml").write_bytes(b"title: \xff\xfe\n")
    module = _load()
    with pytest.raises(module.SeedError) as info:
        module.seed(tmp_path, _service(FakeRepository()), TODAY)
    assert "folder.yaml" in str(info.value)
    assert "latin.yaml" in str(info.value)


def test_import_step_names_the_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A checked text the service rejects stops the seed with the file name."""
    (tmp_path / "bad.yaml").write_text("slug: [", encoding="utf-8")
    monkeypatch.setattr(
        seed_module, "_check", lambda files, today: {f: (f.stem, "slug: [") for f in files}
    )
    with pytest.raises(seed_module.SeedError) as info:
        seed_module.seed(tmp_path, _service(FakeRepository()), TODAY)
    assert "bad.yaml" in str(info.value)


# --- guard and store errors ---------------------------------------------------------


def _seeded() -> FakeRepository:
    repo = FakeRepository()
    _load().seed(DATA_DIR, _service(repo), TODAY)
    return repo


def test_fresh_seed() -> None:
    repo = FakeRepository()
    report = _load().seed(DATA_DIR, _service(repo), TODAY)
    assert len(report.results) == 3
    assert all(r.changed for r in report.results)
    assert report.skipped == 0
    assert len(repo.texts) == 3
    assert sum(len(v) for v in repo.revisions.values()) == 3


def test_rerun_with_identical_files() -> None:
    repo = _seeded()
    report = _load().seed(DATA_DIR, _service(repo), TODAY)
    assert not any(r.changed for r in report.results)
    assert sum(len(v) for v in repo.revisions.values()) == 3


def test_changed_file(tmp_path: Path) -> None:
    for path in DATA_DIR.glob("*.yaml"):
        (tmp_path / path.name).write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
    repo = FakeRepository()
    module = _load()
    module.seed(tmp_path, _service(repo), TODAY)
    target = tmp_path / "pesel.yaml"
    original = target.read_text(encoding="utf-8")
    edited = re.sub(r"last_checked: \S+", "last_checked: 2000-01-01", original, count=1)
    assert edited != original
    target.write_text(edited, encoding="utf-8")
    report = module.seed(tmp_path, _service(repo), TODAY)
    assert {r.slug: r.revision for r in report.results}["pesel"] == 2


def test_admin_upload_survives() -> None:
    repo = FakeRepository()
    repo.preload("pesel", "admin@example")
    report = _load().seed(DATA_DIR, _service(repo), TODAY)
    assert report.skipped == 1
    assert len(report.results) == 2
    assert len(repo.revisions["pesel"]) == 1
    assert "pesel" not in repo.texts


def test_invalid_file_among_valid_writes_nothing(tmp_path: Path) -> None:
    (tmp_path / "a.yaml").write_text(_yaml("a"), encoding="utf-8")
    (tmp_path / "b.yaml").write_text(_yaml("b"), encoding="utf-8")
    (tmp_path / "c.yaml").write_text(_yaml("c", url=""), encoding="utf-8")
    repo = FakeRepository()
    module = _load()
    with pytest.raises(module.SeedError):
        module.seed(tmp_path, _service(repo), TODAY)
    assert repo.saved == []
    assert repo.revisions == {}


def test_missing_directory(tmp_path: Path) -> None:
    module = _load()
    with pytest.raises(module.SeedError):
        module.seed(tmp_path / "nope", _service(FakeRepository()), TODAY)


def test_store_error_names_the_file_without_content() -> None:
    repo = FakeRepository()
    repo.error = ProcedureStoreError("store down")
    module = _load()
    with pytest.raises(module.SeedError) as info:
        module.seed(DATA_DIR, _service(repo), TODAY)
    message = str(info.value)
    assert "pesel.yaml" in message
    assert "schema_version" not in message
    assert "https://" not in message


# --- main() -------------------------------------------------------------------------


class FakeEngine:
    def __init__(self) -> None:
        self.disposed = 0

    def dispose(self) -> None:
        self.disposed += 1


def _patch_main(
    module: ModuleType, monkeypatch: pytest.MonkeyPatch, repo: FakeRepository
) -> tuple[FakeEngine, list[date]]:
    """Replace the engine and the service; record each ``today`` the service is built with."""
    engine = FakeEngine()
    days: list[date] = []

    def build_service(built_on: object, today: date) -> ProcedureService:
        assert built_on is engine
        days.append(today)
        return ProcedureService(repo, today=lambda: today)

    monkeypatch.setattr(module, "build_engine", lambda: engine)
    monkeypatch.setattr(module, "build_service", build_service)
    return engine, days


def test_main_uses_one_today_and_disposes_the_engine(monkeypatch: pytest.MonkeyPatch) -> None:
    module = _load()
    engine, days = _patch_main(module, monkeypatch, FakeRepository())
    seen: list[date] = []
    real_seed = module.seed

    def spy(directory: Path, service: ProcedureService, today: date) -> object:
        seen.append(today)
        return real_seed(directory, service, today)

    monkeypatch.setattr(module, "seed", spy)
    assert module.main([str(DATA_DIR)]) == 0
    assert days == seen
    assert len(days) == 1
    assert engine.disposed == 1


def test_main_disposes_the_engine_on_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    module = _load()
    engine, _ = _patch_main(module, monkeypatch, FakeRepository())
    assert module.main([str(tmp_path)]) != 0
    assert engine.disposed == 1


def test_main_prints_one_line_per_file(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    module = _load()
    _patch_main(module, monkeypatch, FakeRepository())
    assert module.main([str(DATA_DIR)]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines == [
        "pesel revision=1 changed=True",
        "residence-card revision=1 changed=True",
        "tax-id revision=1 changed=True",
        "skipped=0",
    ]


def test_main_exits_non_zero_naming_the_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "broken.yaml").write_text(_yaml("broken", url=""), encoding="utf-8")
    repo = FakeRepository()
    module = _load()
    _patch_main(module, monkeypatch, repo)
    assert module.main([str(tmp_path)]) != 0
    captured = capsys.readouterr()
    assert "broken.yaml" in captured.err
    assert captured.out == ""
    assert repo.saved == []


# --- run order doc ------------------------------------------------------------------


def test_run_order_doc_migrate_before_seed() -> None:
    """Scenario: run order doc."""
    text = DOC.read_text(encoding="utf-8")
    assert SEED_HEADING in text
    section = text.split(SEED_HEADING, 1)[1].split("\n## ", 1)[0]
    assert "migrate" in section
    assert "seed" in section
    assert section.index("migrate") < section.index("seed")
    assert section.index("alembic upgrade head") < section.index("scripts/seed_db.py")


def test_import_uses_the_text_that_was_checked(tmp_path: Path) -> None:
    """A file changed after the check must not import a different slug."""
    (tmp_path / "a.yaml").write_text(_yaml("alpha"), encoding="utf-8")
    repo = FakeRepository()
    original = seed_module._check

    def check_then_change(files: list[Path], today: date) -> object:
        result = original(files, today)
        files[0].write_text(_yaml("beta"), encoding="utf-8")
        return result

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(seed_module, "_check", check_then_change)
        report = seed_module.seed(tmp_path, _service(repo), TODAY)
    assert [r.slug for r in report.results] == ["alpha"]


# --- owner rule of the fake (shared with the PostgreSQL adapter) ---------------------


def _parsed(url: str) -> Procedure:
    return parse_procedure_yaml(_yaml("pesel", url=url), TODAY)


@pytest.mark.parametrize("case", CASES, ids=[c.name for c in CASES])
def test_owner_rule_cases(case: OwnerCase) -> None:
    procedure = _parsed("https://example.gov.pl/new")
    stored = procedure if case.same_content else _parsed("https://example.gov.pl/old")
    repo = FakeRepository()
    before = 0
    if case.newest_actor is not None:
        repo.preload(
            "pesel",
            case.newest_actor,
            stored.model_dump(mode="json", exclude={"revision"}),
        )
        before = 1
    result = repo.save(procedure, CALLER, only_if_owner=case.flag)
    assert result.changed is case.changed
    assert result.skipped is case.skipped
    assert result.revision == before + case.revision_delta
    assert len(repo.revisions["pesel"]) == before + (1 if case.changed else 0)


# --- seed ownership through the flag ------------------------------------------------


def _one_file(tmp_path: Path, url: str) -> None:
    (tmp_path / "pesel.yaml").write_text(_yaml("pesel", url=url), encoding="utf-8")


def _preload_content(repo: FakeRepository, actor: str, url: str) -> None:
    content = _parsed(url).model_dump(mode="json", exclude={"revision"})
    repo.preload("pesel", actor, content)


def test_seed_new_file(tmp_path: Path) -> None:
    """Scenario: new file."""
    _one_file(tmp_path, "https://example.gov.pl/a")
    report = seed_module.seed(tmp_path, _service(FakeRepository()), TODAY)
    assert len(report.results) == 1
    assert report.results[0].changed is True
    assert report.results[0].state is RevisionState.APPROVED
    assert report.skipped == 0


def test_seed_owned_equal_content(tmp_path: Path) -> None:
    """Scenario: seed-owned, equal content."""
    _one_file(tmp_path, "https://example.gov.pl/a")
    repo = FakeRepository()
    _preload_content(repo, "system:seed", "https://example.gov.pl/a")
    report = seed_module.seed(tmp_path, _service(repo), TODAY)
    assert not any(r.changed for r in report.results)
    assert report.skipped == 0


def test_seed_owned_changed_content(tmp_path: Path) -> None:
    """Scenario: seed-owned, changed content."""
    _one_file(tmp_path, "https://example.gov.pl/b")
    repo = FakeRepository()
    _preload_content(repo, "system:seed", "https://example.gov.pl/a")
    report = seed_module.seed(tmp_path, _service(repo), TODAY)
    assert [(r.revision, r.changed) for r in report.results] == [(2, True)]
    assert len(repo.revisions["pesel"]) == 2


@pytest.mark.parametrize("url", ["https://example.gov.pl/a", "https://example.gov.pl/b"])
def test_seed_skips_admin_owned(tmp_path: Path, caplog: pytest.LogCaptureFixture, url: str) -> None:
    """Scenario: admin-owned, equal or changed content."""
    caplog.set_level(logging.INFO, logger="core.procedures.seed")
    _one_file(tmp_path, url)
    repo = FakeRepository()
    _preload_content(repo, "admin@example", "https://example.gov.pl/a")
    report = seed_module.seed(tmp_path, _service(repo), TODAY)
    assert report.skipped == 1
    assert report.results == ()
    assert len(repo.revisions["pesel"]) == 1
    records = [r for r in caplog.records if r.name == "core.procedures.seed"]
    assert [(r.levelno, r.getMessage()) for r in records] == [
        (logging.INFO, "seed skipped pesel: newest revision by another actor")
    ]


def test_admin_owns_helper_is_gone() -> None:
    """Scenario: old check removed."""
    assert not hasattr(seed_module, "_admin_owns")


# --- QA cases added for the seed ownership guard ------------------------------------


def _three_files(tmp_path: Path) -> None:
    for slug in ("alpha", "beta", "pesel"):
        (tmp_path / f"{slug}.yaml").write_text(_yaml(slug), encoding="utf-8")


def _preload_admin_pesel(repo: FakeRepository) -> None:
    content = parse_procedure_yaml(_yaml("pesel"), TODAY).model_dump(
        mode="json", exclude={"revision"}
    )
    repo.preload("pesel", "admin@example.com", content)


def test_qa_007_skipped_file_is_absent_from_the_result_list(tmp_path: Path) -> None:
    _three_files(tmp_path)
    repo = FakeRepository()
    _preload_admin_pesel(repo)
    report = seed_module.seed(tmp_path, _service(repo), TODAY)
    assert [r.slug for r in report.results] == ["alpha", "beta"]
    assert report.skipped == 1


def test_qa_024_repeated_seed_run_is_stable(tmp_path: Path) -> None:
    _three_files(tmp_path)
    repo = FakeRepository()
    _preload_admin_pesel(repo)
    seed_module.seed(tmp_path, _service(repo), TODAY)
    saved_before = len(repo.saved)
    report = seed_module.seed(tmp_path, _service(repo), TODAY)
    assert len(repo.saved) == saved_before
    assert not any(r.changed for r in report.results)
    assert report.skipped == 1


@pytest.mark.parametrize("previous", ["system:seed", "admin-a@example.com"])
def test_qa_012_013_admin_import_without_flag_writes_over_any_actor(previous: str) -> None:
    from core.security import ADMIN, RequestPrincipal, principal_context

    repo = FakeRepository()
    old = _parsed("https://example.gov.pl/old").model_dump(mode="json", exclude={"revision"})
    repo.preload("pesel", previous, old)
    with principal_context(RequestPrincipal(email="admin-b@example.com", role=ADMIN)):
        result = _service(repo).import_procedure(_yaml("pesel", url="https://example.gov.pl/n"))
    assert (result.revision, result.changed, result.skipped) == (2, True, False)
    assert repo.revisions["pesel"][0].actor == "admin-b@example.com"

"""Draft and approval of a procedure on PostgreSQL: readers, races and the migration.

The repository and the service run as ``lawbyai_app``. Each test uses a scratch database.
Skipped if PostgreSQL is unreachable.
"""

from __future__ import annotations

from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from typing import Any

import pytest
import yaml
from alembic import command
from alembic.config import Config
from factories.scratch_db import ScratchDb, scratch_database
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from agents.bureaucracy_assistant import BureaucracyAssistantAgent
from agents.bureaucracy_assistant.lexical_retriever import LexicalRetriever
from agents.bureaucracy_assistant.types import Checklist
from core.procedures import (
    Procedure,
    ProcedureNotFoundError,
    ProcedureService,
    RevisionState,
    Step,
    seed,
)
from core.security import ADMIN, USER, PrincipalRequiredError, RequestPrincipal, principal_context
from plugins.relational_db.procedures import PostgresProcedureRepository

pytestmark = pytest.mark.integration

REPO_ROOT = Path(__file__).resolve().parents[2]
SEED_DIR = REPO_ROOT / "data" / "procedures"
MIN_CONFIDENCE = 0.5
PREVIOUS = "a4c7e2d95b18"
REVISION = "c9e1f4a7d230"
UPLOADER = RequestPrincipal("up@example.com", ADMIN)
APPROVER = RequestPrincipal("approver@example.com", ADMIN)
READER = RequestPrincipal("reader@example.com", USER)
DRAFT, APPROVED = RevisionState.DRAFT, RevisionState.APPROVED
YAML = """\
schema_version: 2
slug: {slug}
title: "{title}"
aliases: ["{title}"]
steps:
  - key: only-step
    text: "Text of {title}."
    source_url: https://example.gov.pl/a
    last_checked: 2026-11-01
    verify_with_office: "Ask."
"""
OLD_ROWS = (
    "INSERT INTO procedure (slug, title, schema_version, revision) VALUES ('old', 'Old', 1, 2)",
    "INSERT INTO procedure_revision (procedure_id, revision, content, actor) "
    "SELECT p.id, n, '{\"slug\": \"old\"}'::jsonb, 'tester' "
    "FROM procedure p, generate_series(1, 2) n WHERE p.slug = 'old'",
)
STATES = "SELECT revision, state, approved_by, approved_at FROM procedure_revision ORDER BY id"
NEW_DRAFT = (
    "INSERT INTO procedure_revision (procedure_id, revision, content, actor) "
    "SELECT id, 3, '{}'::jsonb, 'tester' FROM procedure"
)


def _run(url: str, sql: str, **params: Any) -> list[tuple[Any, ...]]:
    engine = create_engine(url, future=True)
    try:
        with engine.begin() as conn:
            result = conn.execute(text(sql), params)
            return [tuple(row) for row in result.all()] if result.returns_rows else []
    finally:
        engine.dispose()


def _config() -> Config:
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(REPO_ROOT / "migrations"))
    return cfg


@pytest.fixture
def scratch(postgres_url: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[ScratchDb]:
    """An empty scratch database at the previous revision."""
    with scratch_database("procappr") as db:
        monkeypatch.setenv("POSTGRES_URL", db.app_url)
        monkeypatch.setenv("POSTGRES_OWNER_URL", db.owner_url)
        command.upgrade(_config(), PREVIOUS)
        yield db


@pytest.fixture
def old(scratch: ScratchDb) -> ScratchDb:
    """The migration ran over a procedure with two revisions."""
    for sql in OLD_ROWS:
        _run(scratch.owner_url, sql)
    command.upgrade(_config(), REVISION)
    return scratch


@pytest.fixture
def repo(scratch: ScratchDb) -> Iterator[PostgresProcedureRepository]:
    command.upgrade(_config(), "head")
    engine = create_engine(scratch.app_url, future=True)
    try:
        yield PostgresProcedureRepository(engine)
    finally:
        engine.dispose()


@pytest.fixture
def service(repo: PostgresProcedureRepository) -> ProcedureService:
    return ProcedureService(repo)


def _upload(service: ProcedureService, title: str, slug: str = "one") -> int:
    with principal_context(UPLOADER):
        data = YAML.format(slug=slug, title=title).encode()
        result = service.import_procedure_bytes(data)
    assert (result.state, result.changed) == (DRAFT, True)
    return result.revision


def _approve(service: ProcedureService, revision: int, slug: str = "one") -> None:
    with principal_context(APPROVER):
        service.approve_revision(slug, revision)


def _shown(service: ProcedureService, slug: str = "one") -> tuple[str, int | None] | None:
    """What a reader gets, from ``get``. The list must agree with it."""
    found = service.get_procedure(slug)
    listed = [(p.title, p.revision) for p in service.list_procedures() if p.slug == slug]
    shown = None if found is None else (found.title, found.revision)
    assert listed == ([] if shown is None else [shown])
    return shown


def _drafts(service: ProcedureService) -> list[tuple[str, int, int | None]]:
    with principal_context(APPROVER):
        return [(d.slug, d.revision, d.current_revision) for d in service.list_drafts()]


# --- readers and approval -------------------------------------------------------


def test_a_draft_is_invisible_until_its_approval(service: ProcedureService) -> None:
    """Scenarios: an upload creates a draft; an approval makes the draft current."""
    assert _upload(service, "First") == 1
    assert _shown(service) is None
    assert _drafts(service) == [("one", 1, None)]

    _approve(service, 1)
    assert _shown(service) == ("First", 1)
    assert _drafts(service) == []

    assert _upload(service, "Second") == 2
    assert _shown(service) == ("First", 1)
    assert _drafts(service) == [("one", 2, 1)]

    _approve(service, 2)
    assert _shown(service) == ("Second", 2)
    with principal_context(APPROVER):
        history = service.list_revisions("one")
    assert [(r.revision, r.state, r.actor, r.approved_by) for r in history] == [
        (2, APPROVED, UPLOADER.email, APPROVER.email),
        (1, APPROVED, UPLOADER.email, APPROVER.email),
    ]
    assert all(r.approved_at is not None for r in history)


def test_a_second_approval_changes_nothing(service: ProcedureService) -> None:
    _upload(service, "First")
    _approve(service, 1)
    with principal_context(APPROVER):
        first = service.list_revisions("one")
    with principal_context(UPLOADER):
        again = service.approve_revision("one", 1)
        assert service.list_revisions("one") == first
    assert again == first[0]


def test_the_newest_approved_revision_wins(service: ProcedureService) -> None:
    _upload(service, "First")
    _upload(service, "Second")
    _approve(service, 2)
    assert _drafts(service) == []
    _approve(service, 1)
    assert _shown(service) == ("Second", 2)


def test_a_non_admin_cannot_approve(service: ProcedureService) -> None:
    """Scenario: a non-admin cannot approve."""
    _upload(service, "First")
    with principal_context(READER), pytest.raises(PrincipalRequiredError):
        service.approve_revision("one", 1)
    assert _shown(service) is None
    assert _drafts(service) == [("one", 1, None)]


def test_an_unknown_revision_is_not_found(
    service: ProcedureService, repo: PostgresProcedureRepository
) -> None:
    _upload(service, "First")
    for slug, revision in (("one", 2), ("other", 1)):
        with pytest.raises(ProcedureNotFoundError):
            _approve(service, revision, slug)
        assert repo.approve(slug, revision, APPROVER.email) is None


def test_the_same_file_again_keeps_the_state(service: ProcedureService) -> None:
    _upload(service, "First")
    data = YAML.format(slug="one", title="First").encode()
    with principal_context(UPLOADER):
        assert service.import_procedure_bytes(data).state is DRAFT
        service.approve_revision("one", 1)
        again = service.import_procedure_bytes(data)
    assert (again.revision, again.state, again.changed) == (1, APPROVED, False)


def test_parallel_approvals_end_at_the_newest(service: ProcedureService) -> None:
    for number in range(1, 9):
        _upload(service, f"Title {number}")
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(lambda number: _approve(service, number), range(1, 9)))
    assert _shown(service) == ("Title 8", 8)


def test_the_seed_is_live_and_leaves_an_admin_draft(
    service: ProcedureService, tmp_path: Path
) -> None:
    path = tmp_path / "one.yaml"
    path.write_text(YAML.format(slug="one", title="Seed"), encoding="utf-8")
    today = date(2026, 12, 1)
    assert seed(tmp_path, service, today).results[0].state is APPROVED
    assert _shown(service) == ("Seed", 1)

    _upload(service, "Admin")
    path.write_text(YAML.format(slug="one", title="Seed 2"), encoding="utf-8")
    assert seed(tmp_path, service, today).skipped == 1
    assert _shown(service) == ("Seed", 1)
    assert _drafts(service) == [("one", 2, 1)]


def test_a_draft_that_breaks_a_table_rule_fails_at_approval(
    repo: PostgresProcedureRepository, scratch: ScratchDb
) -> None:
    """Nothing is half published: the revision stays a draft."""
    step = Step(
        key="one",
        text="One.",
        source_url="https://example.gov.pl/a",
        last_checked=date(2026, 11, 1),
        verify_with_office="Ask.",
    )
    repo.save(Procedure(schema_version=1, slug="bad", title="Bad", steps=(step,)), "up@x.org")
    _run(
        scratch.owner_url,
        "UPDATE procedure_revision SET content = jsonb_set(content, '{title}', '\"  \"')",
    )
    with pytest.raises(Exception, match=r"^procedure store failed: approve$"):
        repo.approve("bad", 1, APPROVER.email)
    assert _run(scratch.owner_url, STATES) == [(1, "draft", None, None)]
    assert repo.list() == []


# --- migration ------------------------------------------------------------------


def test_existing_revisions_stay_live(old: ScratchDb) -> None:
    assert _run(old.app_url, STATES) == [(1, "approved", None, None), (2, "approved", None, None)]
    assert _run(old.app_url, "SELECT revision FROM procedure") == [(2,)]
    _run(old.app_url, NEW_DRAFT)
    assert _run(old.app_url, STATES)[2] == (3, "draft", None, None)


class _NoChat:
    def chat(self, agent_name: str, messages: list[dict[str, str]]) -> str:
        pytest.fail("the model must not be called")


def _reader_view(service: ProcedureService) -> tuple[object, ...]:
    """What the Procedures page (list, detail) and the Ask page (checklist) give a reader."""
    agent = BureaucracyAssistantAgent(LexicalRetriever(service), service, _NoChat(), MIN_CONFIDENCE)
    listed = service.list_procedures()
    answers = [agent.answer(q) for q in ("How do I get a PESEL number?", "Where is my form Zq9?")]
    assert all(isinstance(answer, Checklist) for answer in answers)
    return listed, [service.get_procedure(p.slug) for p in listed], answers


def _old_seed_files(directory: Path) -> Path:
    """The seed files as a database of that time held them: schema version 2, English only.

    The downgrade refuses a version 3 revision, which such a database cannot hold.
    """
    for path in SEED_DIR.glob("*.yaml"):
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        if data["schema_version"] == 3:
            data["schema_version"] = 2
            data["title"] = data.pop("translations")["en"]["title"]
            for step in data["steps"]:
                step.update(step.pop("translations")["en"])
        text = yaml.safe_dump(data, allow_unicode=True, sort_keys=False)
        (directory / path.name).write_text(text, encoding="utf-8")
    return directory


def test_published_procedures_stay_visible_after_the_upgrade(
    service: ProcedureService, scratch: ScratchDb, tmp_path: Path
) -> None:
    """A database from before the approvals: the seed files, and one admin file with 2 revisions."""
    seed_dir = _old_seed_files(tmp_path)
    seed(seed_dir, service, date.today())
    for number, title in enumerate(("form Zq8", "form Zq9"), start=1):
        _upload(service, title, slug="admin-form")
        _approve(service, number, slug="admin-form")
    slugs = {p.slug for p in service.list_procedures()}
    assert slugs == {"admin-form", "pesel", "residence-card", "tax-id"}
    before = _reader_view(service)

    command.downgrade(_config(), PREVIOUS)
    with pytest.raises(DBAPIError, match="does not exist"):
        _run(scratch.app_url, STATES)
    command.upgrade(_config(), REVISION)
    command.upgrade(_config(), "head")

    assert _reader_view(service) == before
    assert _drafts(service) == []
    # The next start runs the seed again. It changes nothing.
    assert not any(r.changed for r in seed(seed_dir, service, date.today()).results)
    assert _reader_view(service) == before


@pytest.mark.parametrize(
    "assignment",
    ["content = '{}'::jsonb", "actor = 'x'", "created_at = now()", "revision = 9"],
)
def test_the_app_role_cannot_change_a_stored_revision(old: ScratchDb, assignment: str) -> None:
    """``procedure_revision`` stays append-only in content."""
    _run(old.app_url, NEW_DRAFT)
    with pytest.raises(DBAPIError, match="permission denied"):
        _run(old.app_url, f"UPDATE procedure_revision SET {assignment}")  # noqa: S608
    with pytest.raises(DBAPIError, match="permission denied"):
        _run(old.app_url, "DELETE FROM procedure_revision")


@pytest.mark.parametrize("url", ["app_url", "owner_url"])
@pytest.mark.parametrize(
    "assignment", ["state = 'draft'", "approved_by = 'x', approved_at = now()"]
)
def test_an_approval_is_final(old: ScratchDb, url: str, assignment: str) -> None:
    with pytest.raises(DBAPIError, match="cannot change"):
        _run(getattr(old, url), f"UPDATE procedure_revision SET {assignment}")  # noqa: S608


@pytest.mark.parametrize(
    ("assignment", "constraint"),
    [
        ("state = 'live'", "ck_procedure_revision_state"),
        ("approved_by = 'x', approved_at = now()", "ck_procedure_revision_approval"),
        ("state = 'approved', approved_by = 'x'", "ck_procedure_revision_approval"),
        (
            "state = 'approved', approved_by = ' ', approved_at = now()",
            "ck_procedure_revision_approved_by",
        ),
    ],
)
def test_checks_refuse_a_half_approval(old: ScratchDb, assignment: str, constraint: str) -> None:
    _run(old.app_url, NEW_DRAFT)
    with pytest.raises(DBAPIError, match=constraint):
        _run(
            old.app_url,
            f"UPDATE procedure_revision SET {assignment} WHERE revision = 3",  # noqa: S608
        )


def test_downgrade_refuses_a_draft_then_restores_the_schema(old: ScratchDb) -> None:
    _run(old.app_url, NEW_DRAFT)
    with pytest.raises(RuntimeError, match="1 drafts"):
        command.downgrade(_config(), PREVIOUS)
    assert len(_run(old.app_url, STATES)) == 3

    _run(old.owner_url, "DELETE FROM procedure_revision WHERE state = 'draft'")
    command.downgrade(_config(), PREVIOUS)
    columns = _run(
        old.owner_url,
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_name = 'procedure_revision' AND column_name IN "
        "('state', 'approved_by', 'approved_at')",
    )
    assert columns == []
    nullable = "SELECT is_nullable FROM information_schema.columns WHERE table_name = 'procedure' "
    assert _run(old.owner_url, nullable + "AND column_name = 'revision'") == [("NO",)]
    assert _run(
        old.owner_url, "SELECT count(*) FROM pg_proc WHERE proname LIKE 'procedure_revision%'"
    ) == [(0,)]
    command.upgrade(_config(), REVISION)
    assert len(_run(old.app_url, STATES)) == 2

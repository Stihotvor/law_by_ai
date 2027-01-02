"""PostgresProcedureRepository against the procedure tables (procedure-kb T4).

Tests connect as ``lawbyai_app``. The owner ``lawbyai_owner`` reads history,
plants a conflicting revision row and removes the test procedures (the app role
has no DELETE on ``procedure``). The empty-database scenario runs in a scratch
database at head. Skipped if PostgreSQL is unreachable.
"""

from __future__ import annotations

import threading
import time
import uuid
from collections.abc import Callable, Iterator
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from factories.scratch_db import scratch_database
from procedure_owner_cases import CALLER, CASES, OwnerCase
from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.exc import IntegrityError

from core.procedures import ImportResult, Procedure, ProcedureStoreError, RevisionState, Step
from plugins.relational_db.procedures import PostgresProcedureRepository

pytestmark = pytest.mark.integration

REPO_ROOT = Path(__file__).resolve().parents[2]
ACTOR = "admin@example.com"
OTHER_ACTOR = "other-admin@example.com"
READ_BOUND_SECONDS = 0.1
REVISIONS_SQL = (
    "SELECT r.revision, r.actor, r.content FROM procedure_revision r "
    "JOIN procedure p ON p.id = r.procedure_id WHERE p.slug = :slug ORDER BY r.revision"
)
PROCEDURE_ROW_SQL = "SELECT id, revision, updated_at FROM procedure WHERE slug = :slug"
PLANT_REVISION_SQL = (
    "INSERT INTO procedure_revision (procedure_id, revision, content, actor) "
    "VALUES (:pid, :revision, CAST('{\"planted\": true}' AS jsonb), 'planter')"
)

SaveFn = Callable[[Procedure], ImportResult]


def _run(url: str, sql: str, **params: Any) -> list[tuple[Any, ...]]:
    """Run *sql* in one transaction of its own and return the rows."""
    engine = create_engine(url, future=True)
    try:
        with engine.begin() as conn:
            result = conn.execute(text(sql), params)
            return [tuple(row) for row in result.all()] if result.returns_rows else []
    finally:
        engine.dispose()


def _new_slug() -> str:
    return f"t4-{uuid.uuid4().hex[:12]}"


def _procedure(
    slug: str, title: str = "Get a PESEL", texts: tuple[str, ...] = ("One.",)
) -> Procedure:
    steps = tuple(
        Step(
            key=f"step-{index}",
            text=step_text,
            source_url="https://example.gov.pl/pesel",
            last_checked=date(2026, 11, 1),
            verify_with_office="Ask the municipal office.",
        )
        for index, step_text in enumerate(texts)
    )
    return Procedure(schema_version=1, slug=slug, title=title, steps=steps)


def _snapshot(procedure: Procedure) -> dict[str, Any]:
    return procedure.content()


def _at(procedure: Procedure, revision: int) -> Procedure:
    return procedure.model_copy(update={"revision": revision})


class Slugs:
    """Hands out unique slugs and removes their rows as the owner afterwards."""

    def __init__(self, owner_url: str) -> None:
        self._owner_url = owner_url
        self._made: list[str] = []

    def new(self) -> str:
        return self.track(_new_slug())

    def track(self, slug: str) -> str:
        self._made.append(slug)
        return slug

    def purge(self) -> None:
        for slug in self._made:
            _run(
                self._owner_url,
                "DELETE FROM procedure_revision WHERE procedure_id IN "
                "(SELECT id FROM procedure WHERE slug = :slug)",
                slug=slug,
            )
            _run(self._owner_url, "DELETE FROM procedure WHERE slug = :slug", slug=slug)


@pytest.fixture
def slugs(owner_url: str) -> Iterator[Slugs]:
    made = Slugs(owner_url)
    try:
        yield made
    finally:
        made.purge()


@pytest.fixture
def app_engine(postgres_url: str) -> Iterator[Engine]:
    engine = create_engine(postgres_url, future=True)
    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture
def repo(app_engine: Engine) -> PostgresProcedureRepository:
    return PostgresProcedureRepository(app_engine)


# --- first save --------------------------------------------------------------------


def test_first_save_is_revision_one(
    repo: PostgresProcedureRepository, slugs: Slugs, owner_url: str
) -> None:
    """Scenario: first save."""
    procedure = _procedure(slugs.new())
    result = repo.save(procedure, ACTOR, approved=True)
    assert result == ImportResult(
        slug=procedure.slug, revision=1, state=RevisionState.APPROVED, changed=True
    )
    rows = _run(owner_url, REVISIONS_SQL, slug=procedure.slug)
    assert rows == [(1, ACTOR, _snapshot(procedure))]
    assert "revision" not in rows[0][2]
    assert repo.get(procedure.slug) == _at(procedure, 1)


# --- schema version 2 --------------------------------------------------------------


def _version_2(slug: str, aliases: tuple[str, ...] = ("PESEL", "numer PESEL")) -> Procedure:
    base = _procedure(slug, texts=("One.", "Two."))
    steps = (base.steps[0].model_copy(update={"text_pl": "Jeden."}), base.steps[1])
    return Procedure(schema_version=2, slug=slug, title=base.title, aliases=aliases, steps=steps)


def test_version_2_fields_round_trip(
    repo: PostgresProcedureRepository, slugs: Slugs, owner_url: str
) -> None:
    procedure = _version_2(slugs.new())
    repo.save(procedure, ACTOR, approved=True)
    assert repo.get(procedure.slug) == _at(procedure, 1)
    summary = next(s for s in repo.list() if s.slug == procedure.slug)
    assert summary.aliases == ("PESEL", "numer PESEL")
    content = _run(owner_url, REVISIONS_SQL, slug=procedure.slug)[0][2]
    assert content["aliases"] == ["PESEL", "numer PESEL"]
    assert [s["text_pl"] for s in content["steps"]] == ["Jeden.", None]


def test_changed_alias_is_a_new_revision(repo: PostgresProcedureRepository, slugs: Slugs) -> None:
    slug = slugs.new()
    repo.save(_version_2(slug), ACTOR, approved=True)
    assert repo.save(_version_2(slug), ACTOR, approved=True).changed is False
    changed = _version_2(slug, aliases=("PESEL",))
    assert repo.save(changed, ACTOR, approved=True) == ImportResult(
        slug=slug, revision=2, state=RevisionState.APPROVED, changed=True
    )
    assert repo.get(slug) == _at(changed, 2)


def test_version_1_file_equals_its_row_from_before_version_2(
    repo: PostgresProcedureRepository, slugs: Slugs, owner_url: str
) -> None:
    """The stored content of an old import has no version 2 key; a re-import stays a no-op."""
    procedure = _procedure(slugs.new())
    repo.save(procedure, ACTOR, approved=True)
    content = _run(owner_url, REVISIONS_SQL, slug=procedure.slug)[0][2]
    assert "aliases" not in content
    assert "text_pl" not in content["steps"][0]
    assert repo.save(procedure, ACTOR, approved=True).changed is False


# --- identical content -------------------------------------------------------------


def test_identical_content_writes_nothing(
    repo: PostgresProcedureRepository, slugs: Slugs, owner_url: str
) -> None:
    """Scenario: identical content."""
    procedure = _procedure(slugs.new())
    repo.save(procedure, ACTOR, approved=True)
    before = _run(owner_url, PROCEDURE_ROW_SQL, slug=procedure.slug)
    result = repo.save(procedure, OTHER_ACTOR, approved=True)
    assert result == ImportResult(
        slug=procedure.slug, revision=1, state=RevisionState.APPROVED, changed=False
    )
    assert _run(owner_url, PROCEDURE_ROW_SQL, slug=procedure.slug) == before
    assert [row[:2] for row in _run(owner_url, REVISIONS_SQL, slug=procedure.slug)] == [(1, ACTOR)]


# --- changed content ---------------------------------------------------------------


def test_changed_content_is_next_revision(
    repo: PostgresProcedureRepository, slugs: Slugs, owner_url: str
) -> None:
    """Scenario: changed content."""
    slug = slugs.new()
    first = _procedure(slug, texts=("One.", "Two."))
    changed = _procedure(slug, texts=("One, changed.",))
    repo.save(first, ACTOR, approved=True)
    result = repo.save(changed, OTHER_ACTOR, approved=True)
    assert result == ImportResult(slug=slug, revision=2, state=RevisionState.APPROVED, changed=True)
    assert repo.get(slug) == _at(changed, 2)
    rows = _run(owner_url, REVISIONS_SQL, slug=slug)
    assert rows == [(1, ACTOR, _snapshot(first)), (2, OTHER_ACTOR, _snapshot(changed))]
    assert _run(owner_url, PROCEDURE_ROW_SQL, slug=slug)[0][1] == 2


# --- owner flag --------------------------------------------------------------------


@pytest.mark.parametrize("case", CASES, ids=[c.name for c in CASES])
def test_owner_rule_cases(
    case: OwnerCase, repo: PostgresProcedureRepository, slugs: Slugs, owner_url: str
) -> None:
    """Scenarios: new slug, same actor, other actor equal or changed, no flag."""
    slug = slugs.new()
    stored = _procedure(slug, texts=("Old.",))
    sent = stored if case.same_content else _procedure(slug, texts=("New.",))
    before = 0
    if case.newest_actor is not None:
        repo.save(stored, case.newest_actor, approved=True)
        before = 1
    result = repo.save(sent, CALLER, only_if_owner=case.flag, approved=True)
    assert result.changed is case.changed
    assert result.skipped is case.skipped
    assert result.revision == before + case.revision_delta
    rows = _run(owner_url, REVISIONS_SQL, slug=slug)
    assert len(rows) == before + (1 if case.changed else 0)
    expected = sent if case.changed else stored
    if rows:
        assert rows[-1][2] == _snapshot(expected)


# --- failed save keeps old data ----------------------------------------------------


def _bad_step_procedure(slug: str) -> Procedure:
    """A procedure whose step breaks ``ck_procedure_step_source_url`` (pydantic bypassed)."""
    good = _procedure(slug, title="Secret title", texts=("Secret step text.",))
    bad_step = Step.model_construct(**{**good.steps[0].model_dump(), "source_url": "http://x"})
    return Procedure.model_construct(**{**good.model_dump(), "steps": (bad_step,)})


def test_failed_save_keeps_old_data(
    repo: PostgresProcedureRepository, slugs: Slugs, owner_url: str
) -> None:
    """Scenario: failed save keeps old data."""
    slug = slugs.new()
    old = _procedure(slug)
    repo.save(old, ACTOR, approved=True)
    with pytest.raises(ProcedureStoreError) as info:
        repo.save(_bad_step_procedure(slug), OTHER_ACTOR, approved=True)
    assert isinstance(info.value.__cause__, IntegrityError)
    message = str(info.value)
    assert "Secret" not in message
    assert "http://x" not in message
    assert repo.get(slug) == _at(old, 1)
    assert len(_run(owner_url, REVISIONS_SQL, slug=slug)) == 1


def test_the_next_number_follows_the_newest_row(
    repo: PostgresProcedureRepository, slugs: Slugs, owner_url: str
) -> None:
    """A draft above the current revision takes its number: the next save does not collide."""
    slug = slugs.new()
    repo.save(_procedure(slug), ACTOR, approved=True)
    pid = _run(owner_url, PROCEDURE_ROW_SQL, slug=slug)[0][0]
    _run(owner_url, PLANT_REVISION_SQL, pid=pid, revision=2)
    new = _procedure(slug, texts=("New.",))
    assert repo.save(new, OTHER_ACTOR, approved=True).revision == 3
    assert repo.get(slug) == _at(new, 3)


# --- concurrent saves --------------------------------------------------------------


def _save_together(
    repo: PostgresProcedureRepository, procedures: list[Procedure]
) -> list[ImportResult | BaseException]:
    """Run one save per procedure, each in its own thread, released at once."""
    barrier = threading.Barrier(len(procedures))
    outcomes: list[ImportResult | BaseException] = []
    lock = threading.Lock()

    def work(procedure: Procedure) -> None:
        barrier.wait()
        try:
            outcome: ImportResult | BaseException = repo.save(procedure, ACTOR, approved=True)
        except BaseException as error:
            outcome = error
        with lock:
            outcomes.append(outcome)

    threads = [threading.Thread(target=work, args=(p,)) for p in procedures]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    return outcomes


@pytest.mark.parametrize("existing", [False, True], ids=["new_slug", "existing_slug"])
def test_concurrent_saves_get_consecutive_revisions(
    repo: PostgresProcedureRepository, slugs: Slugs, owner_url: str, existing: bool
) -> None:
    """Scenario: concurrent saves."""
    slug = slugs.new()
    base = 0
    if existing:
        repo.save(_procedure(slug, texts=("Base.",)), ACTOR, approved=True)
        base = 1
    contenders = [_procedure(slug, texts=("Thread A.",)), _procedure(slug, texts=("Thread B.",))]
    outcomes = _save_together(repo, contenders)
    errors = [o for o in outcomes if isinstance(o, BaseException)]
    assert errors == []
    revisions = sorted(o.revision for o in outcomes if isinstance(o, ImportResult))
    assert revisions == [base + 1, base + 2]
    rows = _run(owner_url, REVISIONS_SQL, slug=slug)
    assert [row[0] for row in rows] == list(range(1, base + 3))
    current = repo.get(slug)
    assert current is not None
    assert current.revision == base + 2
    assert _snapshot(current) == rows[-1][2]


def test_qa_057_concurrent_identical_content(
    repo: PostgresProcedureRepository, slugs: Slugs, owner_url: str
) -> None:
    slug = slugs.new()
    outcomes = _save_together(repo, [_procedure(slug), _procedure(slug)])
    results = [o for o in outcomes if isinstance(o, ImportResult)]
    assert len(results) == 2
    assert sorted(r.changed for r in results) == [False, True]
    assert len(_run(owner_url, REVISIONS_SQL, slug=slug)) == 1


def test_qa_029_changed_date_adds_a_revision(
    repo: PostgresProcedureRepository, slugs: Slugs
) -> None:
    slug = slugs.new()
    first = _procedure(slug)
    step = first.steps[0].model_copy(update={"last_checked": date(2026, 11, 2)})
    second = first.model_copy(update={"steps": (step,)})
    repo.save(first, ACTOR, approved=True)
    assert repo.save(second, ACTOR, approved=True) == ImportResult(
        slug=slug, revision=2, state=RevisionState.APPROVED, changed=True
    )


def test_qa_066_read_after_engine_disposed(
    repo: PostgresProcedureRepository, app_engine: Engine, slugs: Slugs
) -> None:
    procedure = _procedure(slugs.new(), texts=("One.", "Two."))
    repo.save(procedure, ACTOR, approved=True)
    found = repo.get(procedure.slug)
    app_engine.dispose()
    assert found is not None
    assert [s.text for s in found.steps] == ["One.", "Two."]


def test_qa_085_unknown_slug_is_fast(repo: PostgresProcedureRepository, app_engine: Engine) -> None:
    with app_engine.connect() as conn:
        conn.execute(text("SELECT 1"))
    start = time.perf_counter()
    assert repo.get(_new_slug()) is None
    assert time.perf_counter() - start < READ_BOUND_SECONDS


# --- not found and empty -----------------------------------------------------------


def _alembic_config() -> Config:
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(REPO_ROOT / "migrations"))
    return cfg


@pytest.fixture
def empty_repo(
    postgres_url: str, monkeypatch: pytest.MonkeyPatch
) -> Iterator[PostgresProcedureRepository]:
    """A repository on an empty scratch database migrated to head by the owner."""
    with scratch_database("t4pkb") as db:
        monkeypatch.setenv("POSTGRES_URL", db.app_url)
        monkeypatch.setenv("POSTGRES_OWNER_URL", db.owner_url)
        command.upgrade(_alembic_config(), "head")
        engine = create_engine(db.app_url, future=True)
        try:
            yield PostgresProcedureRepository(engine)
        finally:
            engine.dispose()


def test_not_found_and_empty(empty_repo: PostgresProcedureRepository) -> None:
    """Scenario: not found and empty."""
    assert empty_repo.get("nope") is None
    assert empty_repo.list() == []


def test_unknown_slug_is_none(repo: PostgresProcedureRepository) -> None:
    assert repo.get(_new_slug()) is None


# --- list --------------------------------------------------------------------------


def test_list_is_sorted_by_slug(repo: PostgresProcedureRepository, slugs: Slugs) -> None:
    """``list()`` returns summaries sorted by slug."""
    stem = _new_slug()
    for suffix, title in (("-c", "Third"), ("-a", "First"), ("-b", "Second")):
        repo.save(_procedure(slugs.track(stem + suffix), title=title), ACTOR, approved=True)
    listed = repo.list()
    assert [s.slug for s in listed] == sorted(s.slug for s in listed)
    ours = [s for s in listed if s.slug.startswith(stem)]
    assert [(s.slug, s.title, s.revision) for s in ours] == [
        (stem + "-a", "First", 1),
        (stem + "-b", "Second", 1),
        (stem + "-c", "Third", 1),
    ]


def test_list_returns_revision_and_time(
    repo: PostgresProcedureRepository, slugs: Slugs, owner_url: str
) -> None:
    """Scenario: list returns revision and time."""
    procedure = _procedure(slugs.new())
    repo.save(procedure, ACTOR, approved=True)
    summary = next(s for s in repo.list() if s.slug == procedure.slug)
    stored = _run(owner_url, PROCEDURE_ROW_SQL, slug=procedure.slug)[0]
    assert summary.revision == 1
    assert summary.updated_at == stored[2]


def test_list_revision_grows(repo: PostgresProcedureRepository, slugs: Slugs) -> None:
    """Scenario: revision grows."""
    slug = slugs.new()
    repo.save(_procedure(slug, texts=("One.",)), ACTOR, approved=True)
    before = next(s for s in repo.list() if s.slug == slug)
    repo.save(_procedure(slug, texts=("One, changed.",)), ACTOR, approved=True)
    after = next(s for s in repo.list() if s.slug == slug)
    assert after.revision == 2
    assert after.updated_at >= before.updated_at


# --- reads: one statement, never mixed ---------------------------------------------


def test_get_reads_in_one_statement(
    repo: PostgresProcedureRepository, app_engine: Engine, slugs: Slugs
) -> None:
    """``get`` reads the procedure and its steps in one join statement."""
    procedure = _procedure(slugs.new(), texts=("One.", "Two.", "Three."))
    repo.save(procedure, ACTOR, approved=True)
    statements: list[str] = []

    def record(_conn: Any, _cursor: Any, statement: str, *_args: Any) -> None:
        statements.append(statement)

    event.listen(app_engine, "before_cursor_execute", record)
    try:
        assert repo.get(procedure.slug) == _at(procedure, 1)
    finally:
        event.remove(app_engine, "before_cursor_execute", record)
    selects = [s for s in statements if s.lstrip().upper().startswith("SELECT")]
    assert len(selects) == 1
    assert "JOIN" in selects[0].upper()


def test_reader_never_sees_mixed_state(repo: PostgresProcedureRepository, slugs: Slugs) -> None:
    """A reader during imports sees the title and steps of one revision only."""
    slug = slugs.new()
    versions = [
        _procedure(slug, title="Version A", texts=("A one.", "A two.")),
        _procedure(slug, title="Version B", texts=("B one.", "B two.", "B three.")),
    ]
    repo.save(versions[0], ACTOR, approved=True)
    done = threading.Event()
    failures: list[BaseException] = []

    def write() -> None:
        try:
            for index in range(20):
                repo.save(versions[(index + 1) % 2], ACTOR, approved=True)
        except BaseException as error:
            failures.append(error)
        finally:
            done.set()

    writer = threading.Thread(target=write)
    writer.start()
    reads = 0
    while not done.is_set() or reads == 0:
        current = repo.get(slug)
        assert current is not None
        assert current.model_copy(update={"revision": None}) in versions
        reads += 1
    writer.join(timeout=30)
    assert failures == []


# --- read speed --------------------------------------------------------------------


def test_reads_are_fast(
    repo: PostgresProcedureRepository, app_engine: Engine, slugs: Slugs
) -> None:
    """Scenario: read speed."""
    made = [_procedure(slugs.new(), texts=("One.", "Two.", "Three.")) for _ in range(3)]
    for procedure in made:
        repo.save(procedure, ACTOR, approved=True)
    with app_engine.connect() as conn:  # open the pool connection outside the bound
        conn.execute(text("SELECT 1"))
    for procedure in made:
        start = time.perf_counter()
        assert repo.get(procedure.slug) is not None
        assert time.perf_counter() - start < READ_BOUND_SECONDS
    start = time.perf_counter()
    repo.list()
    assert time.perf_counter() - start < READ_BOUND_SECONDS


# --- schema version 3 --------------------------------------------------------------


def _version_3(slug: str) -> Procedure:
    step = _procedure(slug).steps[0].model_dump()
    return Procedure.model_validate(
        {
            "schema_version": 3,
            "slug": slug,
            "title": "Numer PESEL",
            "translations": {"en": {"title": "PESEL number"}},
            "steps": [step | {"translations": {"en": {"text": "One."}}}],
        }
    )


def test_version_3_translations_round_trip(
    repo: PostgresProcedureRepository, slugs: Slugs
) -> None:
    procedure = _version_3(slugs.new())
    repo.save(procedure, ACTOR, approved=True)

    assert repo.get(procedure.slug) == _at(procedure, 1)
    summary = next(s for s in repo.list() if s.slug == procedure.slug)
    assert summary.translations == procedure.translations
    assert repo.save(procedure, ACTOR, approved=True).changed is False


def test_approved_version_3_draft_is_published(
    repo: PostgresProcedureRepository, slugs: Slugs
) -> None:
    procedure = _version_3(slugs.new())
    repo.save(procedure, ACTOR)
    repo.approve(procedure.slug, 1, ACTOR)

    assert repo.get(procedure.slug) == _at(procedure, 1)

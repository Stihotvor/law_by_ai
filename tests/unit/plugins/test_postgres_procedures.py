"""PostgresProcedureRepository with fake sessions: save flow, reads, error mapping, lock timeout.

The real queries run in ``tests/integration/test_procedure_repository.py``.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import ValidationError
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import OperationalError

from core.procedures import (
    ImportResult,
    PendingDraft,
    Procedure,
    ProcedureStoreError,
    ProcedureSummary,
    RevisionInfo,
    RevisionState,
    Step,
)
from plugins.relational_db import procedures as module
from plugins.relational_db.procedures import PostgresProcedureRepository

SECRET = "Secret step text"  # noqa: S105 - test data


def _row(**overrides: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "slug": "pesel",
        "title": "Get a PESEL",
        "aliases": [],
        "schema_version": 1,
        "revision": 1,
        "key": "step-0",
        "text": SECRET,
        "source_url": "https://example.gov.pl/pesel",
        "last_checked": date(2026, 11, 1),
        "verify_with_office": "Ask the office.",
        "text_pl": None,
        "translations": {},
        "step_translations": {},
    }
    return values | overrides


def _procedure() -> Procedure:
    step = Step(
        key="step-0",
        text="One.",
        source_url="https://example.gov.pl/pesel",
        last_checked=date(2026, 11, 1),
        verify_with_office="Ask the office.",
    )
    return Procedure(schema_version=1, slug="pesel", title="Get a PESEL", steps=(step,))


class FakeSession:
    """Records executed statements; returns *rows* or raises *error* on execute."""

    def __init__(self, rows: list[dict[str, Any]], error: Exception | None = None) -> None:
        self.rows = rows
        self.error = error
        self.calls: list[str] = []

    def __call__(self, engine: object) -> FakeSession:
        return self

    def __enter__(self) -> FakeSession:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def connection(self, **kwargs: Any) -> None:
        self.calls.append("connection")

    def execute(self, stmt: Any, *args: Any) -> Any:
        self.calls.append(str(stmt))
        if self.error is not None:
            raise self.error
        return SimpleNamespace(mappings=lambda: SimpleNamespace(all=lambda: self.rows))


def _repo(monkeypatch: pytest.MonkeyPatch, session: FakeSession) -> PostgresProcedureRepository:
    monkeypatch.setattr(module, "Session", session)
    return PostgresProcedureRepository(engine=object())  # type: ignore[arg-type]


def test_get_maps_an_invalid_stored_row_to_store_error(monkeypatch: pytest.MonkeyPatch) -> None:
    repo = _repo(monkeypatch, FakeSession([_row(source_url="http://plain.example/x")]))
    with pytest.raises(ProcedureStoreError) as info:
        repo.get("pesel")
    assert isinstance(info.value.__cause__, ValidationError)
    assert str(info.value) == "procedure store failed: get"
    assert SECRET not in str(info.value)


def test_get_returns_a_valid_row(monkeypatch: pytest.MonkeyPatch) -> None:
    found = _repo(monkeypatch, FakeSession([_row()])).get("pesel")
    assert found is not None
    assert found.revision == 1


def _lock_timeout() -> OperationalError:
    orig = SimpleNamespace(sqlstate="55P03")
    return OperationalError("UPDATE procedure", {}, orig)  # type: ignore[arg-type]


def test_save_sets_the_lock_timeout_first(monkeypatch: pytest.MonkeyPatch) -> None:
    session = FakeSession([], error=_lock_timeout())
    with pytest.raises(ProcedureStoreError):
        _repo(monkeypatch, session).save(_procedure(), "a@x.org")
    assert session.calls == ["connection", "SET LOCAL lock_timeout = '5s'"]


def test_save_maps_a_lock_timeout_to_store_error(monkeypatch: pytest.MonkeyPatch) -> None:
    error = _lock_timeout()
    with pytest.raises(ProcedureStoreError) as info:
        _repo(monkeypatch, FakeSession([], error=error)).save(_procedure(), "a@x.org")
    assert info.value.__cause__ is error
    assert str(info.value) == "procedure store failed: save"


# --- Scripted session: one canned result per executed statement -------------


class Result:
    """A stand-in for a SQLAlchemy ``Result`` holding one canned value."""

    def __init__(self, value: Any = None) -> None:
        self.value = value

    def one(self) -> Any:
        return self.value

    def scalar_one(self) -> Any:
        return self.value

    def one_or_none(self) -> Any:
        return self.value

    def scalar_one_or_none(self) -> Any:
        return self.value

    def all(self) -> Any:
        return self.value


class ScriptedSession:
    """Returns the next scripted result per ``execute``; records statements and the outcome."""

    def __init__(self, results: list[Result], fail_at: int | None = None) -> None:
        self.results = list(results)
        self.fail_at = fail_at
        self.statements: list[Any] = []
        self.params: list[tuple[Any, ...]] = []
        self.isolation: dict[str, Any] | None = None
        self.outcome: str | None = None

    def __call__(self, engine: object) -> ScriptedSession:
        return self

    def __enter__(self) -> ScriptedSession:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def connection(self, execution_options: dict[str, Any]) -> None:
        self.isolation = execution_options

    def execute(self, stmt: Any, *args: Any) -> Result:
        if self.fail_at == len(self.statements):
            self.statements.append(stmt)
            raise _lock_timeout()
        self.statements.append(stmt)
        self.params.append(args)
        return self.results.pop(0) if self.results else Result()

    def commit(self) -> None:
        self.outcome = "commit"

    def rollback(self) -> None:
        self.outcome = "rollback"

    def sql(self) -> list[str]:
        return [str(stmt.compile(dialect=postgresql.dialect())) for stmt in self.statements]


WHEN = datetime(2026, 11, 1, tzinfo=UTC)
LOCKED = Result(7)  # the procedure id
APPROVED, DRAFT = RevisionState.APPROVED, RevisionState.DRAFT


def _newest(revision: int, *, same: bool, state: RevisionState = APPROVED) -> Result:
    return Result(SimpleNamespace(revision=revision, actor="admin@x.org", state=state, same=same))


def _scripted_repo(
    monkeypatch: pytest.MonkeyPatch, session: ScriptedSession
) -> PostgresProcedureRepository:
    monkeypatch.setattr(module, "Session", session)
    return PostgresProcedureRepository(engine=object())  # type: ignore[arg-type]


def _params(session: ScriptedSession, index: int) -> dict[str, Any]:
    return dict(session.statements[index].compile(dialect=postgresql.dialect()).params)


def test_save_writes_a_draft_and_leaves_the_published_rows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = ScriptedSession([Result(), LOCKED, Result(None)])
    result = _scripted_repo(monkeypatch, session).save(_procedure(), "a@x.org")

    assert result == ImportResult(slug="pesel", revision=1, state=DRAFT, changed=True)
    assert session.outcome == "commit"
    assert session.isolation == {"isolation_level": "READ COMMITTED"}
    sql = session.sql()
    assert sql[0] == "SET LOCAL lock_timeout = '5s'"
    assert "ON CONFLICT (slug) DO UPDATE SET slug = excluded.slug" in sql[1]
    assert "RETURNING procedure.id" in sql[1]
    assert "ORDER BY procedure_revision.revision DESC" in sql[2]
    assert sql[3].startswith("INSERT INTO procedure_revision")
    assert len(sql) == 4
    params = _params(session, 3)
    assert (params["procedure_id"], params["revision"], params["actor"]) == (7, 1, "a@x.org")
    assert params["content"] == _procedure().content()
    assert (params["state"], params["approved_by"], params["approved_at"]) == ("draft", None, None)


def test_approved_save_publishes_the_revision(monkeypatch: pytest.MonkeyPatch) -> None:
    session = ScriptedSession([Result(), LOCKED, Result(None)])
    repo = _scripted_repo(monkeypatch, session)
    result = repo.save(_procedure(), "a@x.org", approved=True)

    assert result == ImportResult(slug="pesel", revision=1, state=APPROVED, changed=True)
    assert session.outcome == "commit"
    sql = session.sql()
    assert [s.split(" ")[:3] for s in sql[3:]] == [
        ["INSERT", "INTO", "procedure_revision"],
        ["DELETE", "FROM", "procedure_step"],
        ["INSERT", "INTO", "procedure_step"],
        ["UPDATE", "procedure", "SET"],
    ]
    assert (_params(session, 3)["state"], _params(session, 3)["approved_by"]) == (
        "approved",
        "a@x.org",
    )
    assert _params(session, 6)["revision"] == 1
    (rows,) = session.params[5]
    assert rows == [
        {
            "procedure_id": 7,
            "position": 0,
            "key": "step-0",
            "text": "One.",
            "source_url": "https://example.gov.pl/pesel",
            "last_checked": date(2026, 11, 1),
            "verify_with_office": "Ask the office.",
            "text_pl": None,
            "translations": {},
        }
    ]


@pytest.mark.parametrize("state", [APPROVED, DRAFT])
def test_save_identical_content_rolls_back_without_writing(
    monkeypatch: pytest.MonkeyPatch, state: RevisionState
) -> None:
    session = ScriptedSession([Result(), LOCKED, _newest(3, same=True, state=state)])
    result = _scripted_repo(monkeypatch, session).save(_procedure(), "a@x.org", approved=True)

    assert result == ImportResult(slug="pesel", revision=3, state=state, changed=False)
    assert session.outcome == "rollback"
    assert len(session.statements) == 3
    assert "procedure_revision.content = CAST(" in session.sql()[2]


def test_qa_018_skip_rolls_back_the_lock_upsert(monkeypatch: pytest.MonkeyPatch) -> None:
    session = ScriptedSession([Result(), LOCKED, _newest(2, same=True)])
    repo = _scripted_repo(monkeypatch, session)
    result = repo.save(_procedure(), "system:seed", only_if_owner=True)

    assert result.skipped is True
    assert result.changed is False
    assert session.outcome == "rollback"
    assert len(session.statements) == 3


def test_save_changed_content_bumps_the_revision(monkeypatch: pytest.MonkeyPatch) -> None:
    session = ScriptedSession([Result(), LOCKED, _newest(3, same=False)])
    result = _scripted_repo(monkeypatch, session).save(_procedure(), "a@x.org", approved=True)

    assert result == ImportResult(slug="pesel", revision=4, state=APPROVED, changed=True)
    assert session.outcome == "commit"
    assert _params(session, 3)["revision"] == 4
    assert _params(session, 6)["revision"] == 4


@pytest.mark.parametrize("fail_at", [1, 2, 3, 4, 5, 6])
def test_save_failure_at_any_step_maps_to_store_error_without_commit(
    monkeypatch: pytest.MonkeyPatch, fail_at: int
) -> None:
    session = ScriptedSession([Result(), LOCKED, _newest(3, same=False)], fail_at=fail_at)
    with pytest.raises(ProcedureStoreError) as info:
        _scripted_repo(monkeypatch, session).save(_procedure(), "a@x.org", approved=True)

    assert isinstance(info.value.__cause__, OperationalError)
    assert str(info.value) == "procedure store failed: save"
    assert session.outcome is None


# --- approve and drafts -----------------------------------------------------------


def _info_row(state: RevisionState, revision: int = 2, **extra: Any) -> Result:
    approved = state is APPROVED
    return Result(
        SimpleNamespace(
            revision=revision,
            actor="up@x.org",
            created_at=WHEN,
            state=state,
            approved_by="b@x.org" if approved else None,
            approved_at=WHEN if approved else None,
            **extra,
        )
    )


def _approve_script(current: int | None) -> list[Result]:
    return [
        Result(),
        Result(SimpleNamespace(id=7, revision=current)),
        _info_row(DRAFT, content=_procedure().content()),
        _info_row(APPROVED),
    ]


@pytest.mark.parametrize("current", [None, 1])
def test_approve_marks_and_publishes(monkeypatch: pytest.MonkeyPatch, current: int | None) -> None:
    session = ScriptedSession(_approve_script(current))
    found = _scripted_repo(monkeypatch, session).approve("pesel", 2, "b@x.org")

    assert found == RevisionInfo(
        revision=2,
        actor="up@x.org",
        created_at=WHEN,
        state=APPROVED,
        approved_by="b@x.org",
        approved_at=WHEN,
    )
    assert session.outcome == "commit"
    sql = session.sql()
    assert sql[0] == "SET LOCAL lock_timeout = '5s'"
    assert sql[1].endswith("FOR UPDATE")
    assert sql[3].startswith("UPDATE procedure_revision SET")
    assert (_params(session, 3)["state"], _params(session, 3)["approved_by"]) == (
        "approved",
        "b@x.org",
    )
    assert _params(session, 6)["revision"] == 2
    assert len(sql) == 7


def test_approve_of_an_older_draft_keeps_the_current_revision(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = ScriptedSession(_approve_script(3))
    found = _scripted_repo(monkeypatch, session).approve("pesel", 2, "b@x.org")
    assert found is not None
    assert found.state is APPROVED
    assert len(session.statements) == 4


def test_approve_twice_changes_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    script = [Result(), Result(SimpleNamespace(id=7, revision=2)), _info_row(APPROVED, content={})]
    session = ScriptedSession(script)
    found = _scripted_repo(monkeypatch, session).approve("pesel", 2, "other@x.org")
    assert found is not None
    assert found.approved_by == "b@x.org"
    assert len(session.statements) == 3


@pytest.mark.parametrize("found", [[], [Result(SimpleNamespace(id=7, revision=1))]])
def test_approve_of_an_unknown_revision_is_none(
    monkeypatch: pytest.MonkeyPatch, found: list[Result]
) -> None:
    session = ScriptedSession([Result(), *found])
    assert _scripted_repo(monkeypatch, session).approve("pesel", 9, "b@x.org") is None


@pytest.mark.parametrize("fail_at", [1, 2, 3, 4, 5, 6])
def test_approve_failure_maps_to_store_error_without_commit(
    monkeypatch: pytest.MonkeyPatch, fail_at: int
) -> None:
    session = ScriptedSession(_approve_script(1), fail_at=fail_at)
    with pytest.raises(ProcedureStoreError, match=r"^procedure store failed: approve$"):
        _scripted_repo(monkeypatch, session).approve("pesel", 2, "b@x.org")
    assert session.outcome is None


def test_list_drafts_maps_rows(monkeypatch: pytest.MonkeyPatch) -> None:
    row = _info_row(DRAFT, slug="pesel", current_revision=None).value
    session = ScriptedSession([Result([row])])
    assert _scripted_repo(monkeypatch, session).list_drafts(5) == [
        PendingDraft(
            slug="pesel",
            current_revision=None,
            revision=2,
            actor="up@x.org",
            created_at=WHEN,
            state=DRAFT,
        )
    ]
    assert "ORDER BY procedure_revision.id DESC" in session.sql()[0]


@pytest.mark.parametrize("limit", [0, 101])
def test_list_drafts_refuses_a_limit_out_of_range(
    monkeypatch: pytest.MonkeyPatch, limit: int
) -> None:
    session = ScriptedSession([])
    with pytest.raises(ValueError, match="limit"):
        _scripted_repo(monkeypatch, session).list_drafts(limit)
    assert session.statements == []


def test_get_returns_none_when_not_found(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _repo(monkeypatch, FakeSession([])).get("missing") is None


def test_get_orders_steps_by_position(monkeypatch: pytest.MonkeyPatch) -> None:
    rows = [_row(key="a", revision=2), _row(key="b", revision=2)]
    found = _repo(monkeypatch, FakeSession(rows)).get("pesel")

    assert found is not None
    assert [step.key for step in found.steps] == ["a", "b"]
    assert (found.slug, found.title, found.revision) == ("pesel", "Get a PESEL", 2)


def test_get_maps_a_database_error_to_store_error(monkeypatch: pytest.MonkeyPatch) -> None:
    error = _lock_timeout()
    with pytest.raises(ProcedureStoreError) as info:
        _repo(monkeypatch, FakeSession([], error=error)).get("pesel")
    assert info.value.__cause__ is error
    assert str(info.value) == "procedure store failed: get"


def test_list_returns_summaries_sorted_by_slug(monkeypatch: pytest.MonkeyPatch) -> None:
    first = datetime(2026, 11, 1, tzinfo=UTC)
    later = datetime(2026, 11, 2, tzinfo=UTC)
    rows = [
        SimpleNamespace(
            slug="a", title="A", aliases=["x"], revision=1, updated_at=first, translations={}
        ),
        SimpleNamespace(
            slug="b", title="B", aliases=[], revision=2, updated_at=later, translations={}
        ),
    ]
    session = ScriptedSession([Result(rows)])
    summaries = _scripted_repo(monkeypatch, session).list()

    assert summaries == [
        ProcedureSummary(slug="a", title="A", aliases=("x",), revision=1, updated_at=first),
        ProcedureSummary(slug="b", title="B", revision=2, updated_at=later),
    ]
    sql = session.sql()[0]
    assert "procedure.revision" in sql
    assert "procedure.updated_at" in sql
    assert sql.endswith("ORDER BY procedure.slug")


def test_list_returns_revision_and_time(monkeypatch: pytest.MonkeyPatch) -> None:
    stamp = datetime(2026, 11, 1, 12, tzinfo=UTC)
    rows = [
        SimpleNamespace(
            slug="a", title="A", aliases=["x"], revision=1, updated_at=stamp, translations={}
        )
    ]
    summary = _scripted_repo(monkeypatch, ScriptedSession([Result(rows)])).list()[0]
    assert (summary.revision, summary.updated_at) == (1, stamp)


def test_list_revision_grows(monkeypatch: pytest.MonkeyPatch) -> None:
    first = datetime(2026, 11, 1, tzinfo=UTC)
    second = datetime(2026, 11, 2, tzinfo=UTC)
    repo_rows = [
        [
            SimpleNamespace(
                slug="a", title="A", aliases=["x"], revision=1, updated_at=first, translations={}
            )
        ],
        [
            SimpleNamespace(
                slug="a", title="A", aliases=["x"], revision=2, updated_at=second, translations={}
            )
        ],
    ]
    session = ScriptedSession([Result(rows) for rows in repo_rows])
    repo = _scripted_repo(monkeypatch, session)
    before, after = repo.list()[0], repo.list()[0]
    assert after.revision == 2
    assert after.updated_at >= before.updated_at


def test_summary_without_revision_is_rejected() -> None:
    with pytest.raises(ValidationError):
        ProcedureSummary.model_validate(
            {"slug": "a", "title": "A", "updated_at": datetime(2026, 11, 1, tzinfo=UTC)}
        )


def test_list_returns_an_empty_list(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _scripted_repo(monkeypatch, ScriptedSession([Result([])])).list() == []


def test_list_maps_a_database_error_to_store_error(monkeypatch: pytest.MonkeyPatch) -> None:
    session = ScriptedSession([], fail_at=0)
    with pytest.raises(ProcedureStoreError) as info:
        _scripted_repo(monkeypatch, session).list()
    assert isinstance(info.value.__cause__, OperationalError)
    assert str(info.value) == "procedure store failed: list"

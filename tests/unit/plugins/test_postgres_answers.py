"""``PostgresAnswerStore`` at unit level with a fake ``Session`` (no PostgreSQL).

The integration twin runs the same cases on a live database with RLS.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any, ClassVar
from uuid import UUID, uuid4

import pytest
from sqlalchemy.exc import OperationalError, SQLAlchemyError

from core.answers import AnswerStoreError, ProcedureRef
from core.citations import Answer, Citation, NoReliableAnswer
from core.security import PrincipalRequiredError, tenant_context
from plugins.relational_db import answers
from plugins.relational_db.answers import PostgresAnswerStore

NOW = datetime(2026, 1, 2, tzinfo=UTC)
SECRET = "secret-question-text"  # noqa: S105


def _citation(n: int = 0, **kw: Any) -> Citation:
    return Citation(source_url=f"https://x/{n}", quote=f"q{n}", confidence=0.5, **kw)


class FakeResult:
    def __init__(self, value: Any = None, rows: list[Any] | None = None, rowcount: int = 0):
        self.value = value
        self.rows = rows or []
        self.rowcount = rowcount

    def one(self) -> Any:
        return self.value

    def scalar_one_or_none(self) -> Any:
        return self.value

    def scalar_one(self) -> Any:
        return self.value

    def scalars(self) -> list[Any]:
        return self.rows


class FakeSession:
    """Records calls; ``script`` maps a statement kind to its result or an exception."""

    instances: ClassVar[list[FakeSession]] = []
    script: ClassVar[dict[str, Any]] = {}

    def __init__(self, engine: Any, **kwargs: Any) -> None:
        self.kwargs = kwargs
        self.executed: list[tuple[str, Any, Any]] = []
        self.committed = False
        self.connection_options: Any = None
        FakeSession.instances.append(self)

    def __enter__(self) -> FakeSession:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def connection(self, **kwargs: Any) -> None:
        self.connection_options = kwargs

    def execute(self, stmt: Any, params: Any = None) -> FakeResult:
        kind = self._kind(stmt)
        self.executed.append((kind, stmt, params))
        out = FakeSession.script.get(kind, FakeResult())
        if isinstance(out, Exception):
            raise out
        return out  # type: ignore[no-any-return]

    @staticmethod
    def _kind(stmt: Any) -> str:
        sql = str(stmt).lstrip().upper()
        for word in ("SET LOCAL", "SELECT PUBLIC", "INSERT INTO CITATION", "INSERT", "DELETE"):
            if sql.startswith(word):
                return word
        return "SELECT:" + ("citation" if "FROM CITATION" in sql else "answer")

    def commit(self) -> None:
        self.committed = True

    def of(self, kind: str) -> list[tuple[str, Any, Any]]:
        return [e for e in self.executed if e[0] == kind]


@pytest.fixture(autouse=True)
def _fake(monkeypatch: pytest.MonkeyPatch) -> None:
    FakeSession.instances = []
    FakeSession.script = {}
    monkeypatch.setattr(answers, "Session", FakeSession)


def _store(monkeypatch: pytest.MonkeyPatch, registered: bool = True) -> PostgresAnswerStore:
    applied: list[object] = []
    monkeypatch.setattr(answers.event, "contains", lambda *_a: registered)
    monkeypatch.setattr(answers, "apply_tenant_rls", applied.append)
    engine = object()
    store = PostgresAnswerStore(engine)  # type: ignore[arg-type]
    assert bool(applied) is (not registered)
    assert not registered or store._engine is engine
    return store


def _params(stmt: Any) -> dict[str, Any]:
    return dict(stmt.compile().params)


def test_constructor_registers_hook_when_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    _store(monkeypatch, registered=False)


def test_save_answer_writes_in_one_transaction(monkeypatch: pytest.MonkeyPatch) -> None:
    store = _store(monkeypatch)
    aid = uuid4()
    FakeSession.script["INSERT"] = FakeResult(SimpleNamespace(id=aid, created_at=NOW))
    result = Answer(citations=(_citation(0, law="L"), _citation(1)), confidence=0.8, notice="n")
    with tenant_context("T"):
        stored = store.save("u1", "why?", result)
    s = FakeSession.instances[0]
    assert stored.id == aid
    assert stored.created_at == NOW
    assert stored.result is result
    assert (stored.user_id, stored.question) == ("u1", "why?")
    assert s.committed
    assert s.kwargs == {"expire_on_commit": False}
    assert s.connection_options == {"execution_options": answers.ISOLATION}
    assert answers.ISOLATION == {"isolation_level": "READ COMMITTED"}
    assert "lock_timeout = '5s'" in str(s.of("SET LOCAL")[0][1])
    values = _params(s.of("INSERT")[0][1])
    assert values["tenant_id"] == "T"
    assert values["kind"] == "answer"
    assert values["confidence"] == 0.8
    assert values["notice"] == "n"
    rows = s.of("INSERT INTO CITATION")[0][2]
    assert [r["position"] for r in rows] == [0, 1]
    assert rows[0]["answer_id"] == aid
    assert rows[0]["tenant_id"] == "T"
    assert rows[0]["law"] == "L"
    assert rows[1]["source_url"] == "https://x/1"


def test_save_no_answer_without_citations(monkeypatch: pytest.MonkeyPatch) -> None:
    store = _store(monkeypatch)
    FakeSession.script["INSERT"] = FakeResult(SimpleNamespace(id=uuid4(), created_at=NOW))
    with tenant_context("T"):
        store.save("u1", "q", NoReliableAnswer(closest_sources=(), notice="n"))
    s = FakeSession.instances[0]
    values = _params(s.of("INSERT")[0][1])
    assert values["kind"] == "no_reliable_answer"
    assert values["confidence"] is None
    assert len(s.of("INSERT")) == 1
    assert s.of("INSERT INTO CITATION") == []
    assert s.committed


def test_save_no_answer_stores_closest_sources(monkeypatch: pytest.MonkeyPatch) -> None:
    store = _store(monkeypatch)
    FakeSession.script["INSERT"] = FakeResult(SimpleNamespace(id=uuid4(), created_at=NOW))
    with tenant_context("T"):
        store.save("u1", "q", NoReliableAnswer(closest_sources=(_citation(),), notice="n"))
    assert len(FakeSession.instances[0].of("INSERT INTO CITATION")[0][2]) == 1


def test_save_with_a_procedure_writes_both_columns(monkeypatch: pytest.MonkeyPatch) -> None:
    store = _store(monkeypatch)
    aid = uuid4()
    FakeSession.script["INSERT"] = FakeResult(SimpleNamespace(id=aid, created_at=NOW))
    result = Answer(citations=(_citation(),), confidence=0.8, notice="n")
    procedure = ProcedureRef("pesel", 3)
    with tenant_context("T"):
        stored = store.save("u1", "why?", result, procedure=procedure)
    s = FakeSession.instances[0]
    values = _params(s.of("INSERT")[0][1])
    assert values["procedure_slug"] == "pesel"
    assert values["procedure_revision"] == 3
    assert stored.procedure == procedure


def test_save_without_a_procedure_writes_both_columns_null(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = _store(monkeypatch)
    FakeSession.script["INSERT"] = FakeResult(SimpleNamespace(id=uuid4(), created_at=NOW))
    with tenant_context("T"):
        stored = store.save("u1", "q", NoReliableAnswer(closest_sources=(), notice="n"))
    values = _params(FakeSession.instances[0].of("INSERT")[0][1])
    assert values["procedure_slug"] is None
    assert values["procedure_revision"] is None
    assert stored.procedure is None


def test_save_without_tenant_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    store = _store(monkeypatch)
    with pytest.raises(PrincipalRequiredError):
        store.save("u", "q", NoReliableAnswer((), "n"))
    assert FakeSession.instances == []


def test_reads_without_tenant_return_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    store = _store(monkeypatch)
    assert store.get(uuid4(), "u") is None
    assert store.list_for_user("u", 10) == []
    assert FakeSession.instances == []


def _answer_row(
    aid: UUID,
    kind: str = "answer",
    confidence: float | None = 0.7,
    procedure_slug: str | None = None,
    procedure_revision: int | None = None,
) -> Any:
    return SimpleNamespace(
        id=aid, user_id="u", question="q", kind=kind, confidence=confidence,
        notice="n", created_at=NOW,
        procedure_slug=procedure_slug, procedure_revision=procedure_revision,
    )  # fmt: skip


def _citation_row(aid: UUID, n: int) -> Any:
    return SimpleNamespace(
        answer_id=aid, source_url=f"https://x/{n}", quote=f"q{n}", confidence=0.5,
        law="L", article="A", paragraph="P", document_id="D",
        verify_with_office=None, last_checked=None,
    )  # fmt: skip


def test_get_returns_answer_with_citations(monkeypatch: pytest.MonkeyPatch) -> None:
    store = _store(monkeypatch)
    aid = uuid4()
    FakeSession.script["SELECT:answer"] = FakeResult(_answer_row(aid))
    FakeSession.script["SELECT:citation"] = FakeResult(
        rows=[_citation_row(aid, 0), _citation_row(aid, 1)]
    )
    with tenant_context("T"):
        got = store.get(aid, "u")
    s = FakeSession.instances[0]
    assert got is not None
    assert got.id == aid
    assert got.created_at == NOW
    assert isinstance(got.result, Answer)
    assert got.result.confidence == 0.7
    assert got.result.notice == "n"
    assert got.result.citations[1] == Citation(
        "https://x/1", "q1", 0.5, law="L", article="A", paragraph="P", document_id="D"
    )
    assert got.procedure is None
    assert s.connection_options == {"execution_options": answers.READ_ISOLATION}
    assert answers.READ_ISOLATION == {"isolation_level": "REPEATABLE READ"}
    assert s.of("SET LOCAL") == []
    assert not s.committed
    params = _params(s.of("SELECT:answer")[0][1])
    assert sorted(params.values(), key=str) == sorted([aid, "u", "T"], key=str)


def test_get_returns_the_stored_procedure(monkeypatch: pytest.MonkeyPatch) -> None:
    store = _store(monkeypatch)
    aid = uuid4()
    FakeSession.script["SELECT:answer"] = FakeResult(
        _answer_row(aid, procedure_slug="pesel", procedure_revision=3)
    )
    FakeSession.script["SELECT:citation"] = FakeResult(rows=[_citation_row(aid, 0)])
    with tenant_context("T"):
        got = store.get(aid, "u")
    assert got is not None
    assert got.procedure == ProcedureRef("pesel", 3)


def test_get_missing_returns_none(monkeypatch: pytest.MonkeyPatch) -> None:
    store = _store(monkeypatch)
    FakeSession.script["SELECT:answer"] = FakeResult(None)
    with tenant_context("T"):
        assert store.get(uuid4(), "u") is None
    assert FakeSession.instances[0].of("SELECT:citation") == []


def test_get_no_reliable_answer_kind(monkeypatch: pytest.MonkeyPatch) -> None:
    store = _store(monkeypatch)
    aid = uuid4()
    FakeSession.script["SELECT:answer"] = FakeResult(_answer_row(aid, "no_reliable_answer", None))
    FakeSession.script["SELECT:citation"] = FakeResult(rows=[_citation_row(aid, 0)])
    with tenant_context("T"):
        got = store.get(aid, "u")
    assert got is not None
    assert isinstance(got.result, NoReliableAnswer)
    assert len(got.result.closest_sources) == 1
    assert got.result.notice == "n"


def test_list_for_user_groups_citations_and_filters(monkeypatch: pytest.MonkeyPatch) -> None:
    store = _store(monkeypatch)
    a1, a2 = uuid4(), uuid4()
    FakeSession.script["SELECT:answer"] = FakeResult(rows=[_answer_row(a1), _answer_row(a2)])
    FakeSession.script["SELECT:citation"] = FakeResult(rows=[_citation_row(a2, 0)])
    with tenant_context("T"):
        out = store.list_for_user("u", 5)
    assert [o.id for o in out] == [a1, a2]
    assert isinstance(out[0].result, Answer)
    assert out[0].result.citations == ()
    assert isinstance(out[1].result, Answer)
    assert len(out[1].result.citations) == 1
    assert FakeSession.instances[0].connection_options == {
        "execution_options": answers.READ_ISOLATION
    }
    sql = str(FakeSession.instances[0].of("SELECT:answer")[0][1].compile()).lower()
    assert "limit" in sql
    assert "desc" in sql


def test_purge_expired_calls_function(monkeypatch: pytest.MonkeyPatch) -> None:
    store = _store(monkeypatch)
    FakeSession.script["SELECT PUBLIC"] = FakeResult(42)
    assert store.purge_expired(90, 1000) == 42
    s = FakeSession.instances[0]
    assert s.of("SELECT PUBLIC")[0][2] == {"days": 90, "batch": 1000}
    assert s.committed
    assert len(s.of("SET LOCAL")) == 1


class _Orig:
    def __init__(self, **attrs: str) -> None:
        self.__dict__.update(attrs)


def _db_error(**attrs: str) -> SQLAlchemyError:
    return OperationalError(f"INSERT {SECRET}", {"p": SECRET}, _Orig(**attrs))  # type: ignore[arg-type]


def _calls(store: PostgresAnswerStore) -> dict[str, Any]:
    result = NoReliableAnswer((), "n")
    return {
        "save": lambda: store.save("u", SECRET, result),
        "get": lambda: store.get(uuid4(), "u"),
        "list_for_user": lambda: store.list_for_user("u", 1),
        "purge_expired": lambda: store.purge_expired(90, 10),
    }


@pytest.mark.parametrize("operation", ["save", "get", "list_for_user", "purge_expired"])
def test_database_error_maps_without_data(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, operation: str
) -> None:
    store = _store(monkeypatch)
    FakeSession.script.update(
        {k: _db_error(sqlstate="40001") for k in ("INSERT", "DELETE", "SELECT PUBLIC")}
    )
    FakeSession.script["SELECT:answer"] = _db_error(sqlstate="40001")
    with tenant_context("T"), caplog.at_level(logging.DEBUG), pytest.raises(AnswerStoreError) as e:
        _calls(store)[operation]()
    assert (e.value.operation, e.value.sqlstate) == (operation, "40001")
    assert e.value.__cause__ is None
    assert e.value.__suppress_context__
    assert SECRET not in str(e.value)
    assert SECRET not in caplog.text
    assert f"operation={operation} sqlstate=40001" in caplog.text
    assert not any(s.committed for s in FakeSession.instances)


def test_sqlstate_prefers_sqlstate_then_pgcode_then_none() -> None:
    assert answers._sqlstate(_db_error(sqlstate="A", pgcode="B")) == "A"
    assert answers._sqlstate(_db_error(pgcode="B")) == "B"
    assert answers._sqlstate(_db_error()) is None
    assert answers._sqlstate(_db_error(sqlstate=5)) is None  # type: ignore[arg-type]
    assert answers._sqlstate(SQLAlchemyError("x")) is None


def _answer_of(n: int, **kw: Any) -> Answer:
    return Answer(tuple(_citation(i, **kw) for i in range(n)), 0.9, "notice")


def _saved(store: PostgresAnswerStore, question: str, result: Answer | NoReliableAnswer) -> None:
    FakeSession.script["INSERT"] = FakeResult(SimpleNamespace(id=uuid4(), created_at=NOW))
    with tenant_context("T"):
        store.save("u", question, result)


@pytest.mark.parametrize("question", ["", "   \n", "x" * 4001])
def test_save_bad_question(monkeypatch: pytest.MonkeyPatch, question: str) -> None:
    store = _store(monkeypatch)
    with tenant_context("T"), pytest.raises(ValueError, match="question"):
        store.save("u", question, _answer_of(1))
    assert FakeSession.instances == []


def test_save_text_caps_are_inclusive(monkeypatch: pytest.MonkeyPatch) -> None:
    store = _store(monkeypatch)
    _saved(
        store,
        "x" * 4000,
        _answer_of(1, law="l" * 200, article="a" * 200, paragraph="p" * 200, document_id="d" * 64),
    )
    _saved(store, "q", Answer(_answer_of(1).citations, 0.9, "n" * 2000))
    _saved(store, "q", _answer_of(100))


@pytest.mark.parametrize(
    ("kw", "field"),
    [
        ({"quote": "x" * 4001}, "quote"),
        ({"quote": " "}, "quote"),
        ({"source_url": ""}, "source_url"),
        ({"source_url": "https://x.pl/" + "a" * 1024}, "source_url"),
        ({"law": "x" * 201}, "law"),
        ({"article": "x" * 201}, "article"),
        ({"paragraph": "x" * 201}, "paragraph"),
        ({"document_id": "d" * 65}, "document_id"),
    ],
)
def test_save_bad_citation_field(
    monkeypatch: pytest.MonkeyPatch, kw: dict[str, str], field: str
) -> None:
    store = _store(monkeypatch)
    citation = Citation(**{"source_url": "https://x.pl/a", "quote": "q", "confidence": 0.9, **kw})
    with tenant_context("T"), pytest.raises(ValueError, match=field):
        store.save("u", "q", Answer((citation,), 0.9, "n"))
    assert FakeSession.instances == []


@pytest.mark.parametrize(
    ("result", "match"),
    [
        (Answer((), 0.9, "n"), "at least one"),
        (Answer(_answer_of(1).citations, 0.9, "n" * 2001), "notice"),
        (NoReliableAnswer((), " "), "notice"),
        (_answer_of(101), "100"),
        (NoReliableAnswer(_answer_of(101).citations, "n"), "100"),
    ],
)
def test_save_bad_result(
    monkeypatch: pytest.MonkeyPatch, result: Answer | NoReliableAnswer, match: str
) -> None:
    store = _store(monkeypatch)
    with tenant_context("T"), pytest.raises(ValueError, match=match):
        store.save("u", "q", result)
    assert FakeSession.instances == []


@pytest.mark.parametrize("limit", [0, -1, 101])
def test_list_limit_out_of_range(monkeypatch: pytest.MonkeyPatch, limit: int) -> None:
    store = _store(monkeypatch)
    with tenant_context("T"), pytest.raises(ValueError, match="limit"):
        store.list_for_user("u", limit)
    assert FakeSession.instances == []


def test_list_limit_bounds_and_default(monkeypatch: pytest.MonkeyPatch) -> None:
    store = _store(monkeypatch)
    with tenant_context("T"):
        for args in [("u",), ("u", 1), ("u", 100)]:
            assert store.list_for_user(*args) == []


@pytest.mark.parametrize(
    ("slug", "others", "tick_deletes"), [(None, None, 0), ("pesel", None, 1), ("pesel", 1, 0)]
)
def test_delete_drops_the_ticks_only_with_the_last_answer_of_a_procedure(
    monkeypatch: pytest.MonkeyPatch, slug: str | None, others: int | None, tick_deletes: int
) -> None:
    store = _store(monkeypatch)
    FakeSession.script["DELETE"] = FakeResult(SimpleNamespace(procedure_slug=slug))
    FakeSession.script["SELECT:answer"] = FakeResult(others)
    monkeypatch.setattr(FakeResult, "one_or_none", FakeResult.one, raising=False)
    monkeypatch.setattr(FakeResult, "first", FakeResult.one, raising=False)
    with tenant_context("T"):
        assert store.delete(uuid4(), "u1") is True
    session = FakeSession.instances[0]
    assert len(session.of("DELETE")) == 1 + tick_deletes
    assert session.committed


def test_delete_of_a_missing_answer_changes_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    store = _store(monkeypatch)
    monkeypatch.setattr(FakeResult, "one_or_none", FakeResult.one, raising=False)
    with tenant_context("T"):
        assert store.delete(uuid4(), "u1") is False
    session = FakeSession.instances[0]
    assert len(session.of("DELETE")) == 1
    assert not session.committed


def test_delete_without_a_tenant_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(PrincipalRequiredError):
        _store(monkeypatch).delete(uuid4(), "u1")
    assert FakeSession.instances == []

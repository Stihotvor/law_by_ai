"""PostgresAnswerStore against the answer tables (answer-persistence T3).

Leak tests 1, 5, 6, 7, 8 and 14 of the decision, plus round trips and the
error mapping. A scratch database at head holds the data: the owner
``lawbyai_owner`` sets up tenants and users and counts rows, the store runs as
``lawbyai_app`` under ``tenant_context``. Skipped if PostgreSQL is unreachable.
"""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import Iterator
from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from factories.scratch_db import ScratchDb, scratch_database, tenant_sql
from sqlalchemy import Engine, create_engine
from sqlalchemy import text as sql_text

from core.answers import AnswerStoreError, ProcedureRef, StoredAnswer
from core.citations import Answer, Citation, NoReliableAnswer
from core.procedures import Procedure
from core.security import PrincipalRequiredError, tenant_context
from plugins.relational_db.answers import PostgresAnswerStore
from plugins.relational_db.procedures import PostgresProcedureRepository
from plugins.relational_db.progress import PostgresProgressStore

pytestmark = pytest.mark.integration

REPO_ROOT = Path(__file__).resolve().parents[2]
FOREIGN_KEY_VIOLATION = "23503"
SECRET_QUESTION = "secret-question-text-7f3a"  # noqa: S105
SECRET_QUOTE = "secret-quote-text-9c1d"  # noqa: S105
NOTICE = "This is not legal advice."
# Loose on purpose: it catches a hang or a retry loop, not slowness, on a shared CI host.
SAVE_BOUND_SECONDS = 1.0

INSERT_TENANT = "INSERT INTO tenants (id, name) VALUES (:id, 'answer store test')"
INSERT_USER = (
    "INSERT INTO users (id, tenant_id, email, password_hash, role, name, is_active) "
    "VALUES (:id, :tid, :email, 'h', 'user', '', true)"
)
COUNT = "SELECT count(*) FROM {table}"


def _alembic_config() -> Config:
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(REPO_ROOT / "migrations"))
    return cfg


def _citation(index: int = 0, **extra: Any) -> Citation:
    return Citation(
        source_url=f"https://example.gov.pl/{index}",
        quote=f"{SECRET_QUOTE} {index}",
        confidence=0.9 - index / 100,
        **extra,
    )


def _answer(count: int = 2) -> Answer:
    citations = tuple(_citation(i, law="Kodeks", article=str(i)) for i in range(count))
    return Answer(citations=citations, confidence=0.9, notice=NOTICE)


class World:
    """A scratch database with helpers to make tenants and users and to count rows."""

    def __init__(self, db: ScratchDb) -> None:
        self.db = db

    def tenant(self, users: int = 1) -> tuple[str, list[str]]:
        """Make a tenant and *users* users as the owner; return the ids."""
        tid = f"t-{uuid.uuid4().hex[:10]}"
        tenant_sql(self.db.owner_url, tid, INSERT_TENANT, id=tid)
        ids = [f"u-{uuid.uuid4().hex[:10]}" for _ in range(users)]
        for uid in ids:
            email = f"{uid}@x.pl"
            tenant_sql(self.db.owner_url, tid, INSERT_USER, id=uid, tid=tid, email=email)
        return tid, ids

    def count(self, tenant: str, table: str) -> int:
        """Rows of *table* that *tenant* sees, counted as the owner."""
        rows = tenant_sql(self.db.owner_url, tenant, COUNT.format(table=table))
        return int(rows[0][0])


@pytest.fixture(scope="module")
def scratch() -> Iterator[ScratchDb]:
    """Throwaway database at head, migrated by the owner."""
    with scratch_database("ansstore") as db, pytest.MonkeyPatch.context() as mp:
        mp.setenv("POSTGRES_URL", db.app_url)
        mp.setenv("POSTGRES_OWNER_URL", db.owner_url)
        command.upgrade(_alembic_config(), "head")
        yield db


@pytest.fixture
def world(scratch: ScratchDb) -> World:
    return World(scratch)


@pytest.fixture
def engine(scratch: ScratchDb) -> Iterator[Engine]:
    eng = create_engine(scratch.app_url, future=True)
    try:
        yield eng
    finally:
        eng.dispose()


@pytest.fixture
def store(engine: Engine) -> PostgresAnswerStore:
    return PostgresAnswerStore(engine)


def _save(
    store: PostgresAnswerStore,
    tenant: str,
    user: str,
    result: Answer | NoReliableAnswer | None = None,
    question: str = SECRET_QUESTION,
) -> StoredAnswer:
    with tenant_context(tenant):
        return store.save(user, question, result or _answer())


# --- round trips ------------------------------------------------------------------------


def test_save_get_list_round_trip_in_position_order(
    store: PostgresAnswerStore, world: World
) -> None:
    tenant, (user,) = world.tenant()
    saved = _save(store, tenant, user, _answer(10))
    with tenant_context(tenant):
        got = store.get(saved.id, user)
        listed = store.list_for_user(user)
    assert got is not None
    assert got.result == saved.result
    assert (got.id, got.user_id, got.question) == (saved.id, user, SECRET_QUESTION)
    assert [item.id for item in listed] == [saved.id]
    assert world.count(tenant, "citation") == 10


def test_office_note_and_check_date_round_trip(store: PostgresAnswerStore, world: World) -> None:
    tenant, (user,) = world.tenant()
    citations = (
        replace(_citation(0), verify_with_office="Ask.", last_checked=date(2026, 11, 1)),
        _citation(1),
    )
    saved = _save(store, tenant, user, Answer(citations, 0.9, NOTICE))
    with tenant_context(tenant):
        got = store.get(saved.id, user)
    assert got is not None
    assert isinstance(got.result, Answer)
    assert got.result.citations == citations


def test_no_reliable_answer_round_trip(store: PostgresAnswerStore, world: World) -> None:
    tenant, (user,) = world.tenant()
    refusal = NoReliableAnswer(closest_sources=(_citation(0), _citation(1)), notice=NOTICE)
    saved = _save(store, tenant, user, refusal)
    with tenant_context(tenant):
        got = store.get(saved.id, user)
    assert got is not None
    assert got.result == refusal


def test_save_get_list_round_trip_with_a_procedure(
    store: PostgresAnswerStore, world: World
) -> None:
    tenant, (user,) = world.tenant()
    procedure = ProcedureRef("pesel", 3)
    with tenant_context(tenant):
        saved = store.save(user, SECRET_QUESTION, _answer(), procedure=procedure)
        got = store.get(saved.id, user)
        listed = store.list_for_user(user)
    assert saved.procedure == procedure
    assert got is not None
    assert got.procedure == procedure
    assert [item.procedure for item in listed] == [procedure]


def test_save_without_a_procedure_leaves_it_none(store: PostgresAnswerStore, world: World) -> None:
    refusal = NoReliableAnswer(closest_sources=(_citation(0),), notice=NOTICE)
    tenant, (user,) = world.tenant()
    saved = _save(store, tenant, user, refusal)
    assert saved.procedure is None
    with tenant_context(tenant):
        got = store.get(saved.id, user)
    assert got is not None
    assert got.procedure is None


def test_a_procedure_with_a_refusal_raises_and_writes_nothing(
    store: PostgresAnswerStore, world: World
) -> None:
    refusal = NoReliableAnswer(closest_sources=(_citation(0),), notice=NOTICE)
    tenant, (user,) = world.tenant()
    with tenant_context(tenant), pytest.raises(ValueError, match="procedure"):
        store.save(user, SECRET_QUESTION, refusal, procedure=ProcedureRef("pesel", 3))
    with tenant_context(tenant):
        assert store.list_for_user(user) == []
    assert world.count(tenant, "answer") == 0


def test_list_is_newest_first_and_honors_limit(store: PostgresAnswerStore, world: World) -> None:
    tenant, (user,) = world.tenant()
    ids = [_save(store, tenant, user, _answer(1)).id for _ in range(3)]
    with tenant_context(tenant):
        everything = store.list_for_user(user)
        one = store.list_for_user(user, 1)
    assert [item.id for item in everything] == ids[::-1]
    assert [item.id for item in one] == [ids[-1]]


def test_save_and_get_of_ten_citations_are_fast(store: PostgresAnswerStore, world: World) -> None:
    tenant, (user,) = world.tenant()
    _save(store, tenant, user, _answer(10))  # warm the pool and the statement cache
    start = time.perf_counter()
    saved = _save(store, tenant, user, _answer(10))
    with tenant_context(tenant):
        assert store.get(saved.id, user) is not None
    assert time.perf_counter() - start < SAVE_BOUND_SECONDS


# --- leak test 1 ------------------------------------------------------------------------


def test_1_other_tenant_sees_nothing(store: PostgresAnswerStore, world: World) -> None:
    tenant_a, (user_a,) = world.tenant()
    tenant_b, (user_b,) = world.tenant()
    procedure = ProcedureRef("pesel", 3)
    with tenant_context(tenant_a):
        saved = store.save(user_a, SECRET_QUESTION, _answer(3), procedure=procedure)
    with tenant_context(tenant_b):
        assert store.get(saved.id, user_a) is None
        assert store.get(saved.id, user_b) is None
        assert store.list_for_user(user_a) == []
    with tenant_context(tenant_a):
        got = store.get(saved.id, user_a)
    assert got is not None
    assert len(got.result.citations if isinstance(got.result, Answer) else ()) == 3
    assert got.procedure == procedure
    assert world.count(tenant_a, "citation") == 3


def test_get_and_list_without_a_tenant_return_nothing(
    store: PostgresAnswerStore, world: World
) -> None:
    tenant, (user,) = world.tenant()
    saved = _save(store, tenant, user)
    with tenant_context(None):
        assert store.get(saved.id, user) is None
        assert store.list_for_user(user) == []
    assert world.count(tenant, "answer") == 1


# --- leak test 5 ------------------------------------------------------------------------


def test_5_save_for_a_user_of_another_tenant_fails_without_leaking_text(
    store: PostgresAnswerStore, world: World, caplog: pytest.LogCaptureFixture
) -> None:
    tenant_a, _ = world.tenant()
    tenant_b, (user_b,) = world.tenant()
    # Engine logging (echo, SQL parameters) must not hide or cause a leak in this test.
    caplog.set_level(logging.WARNING, logger="sqlalchemy")
    with (
        caplog.at_level(logging.DEBUG),
        tenant_context(tenant_a),
        pytest.raises(AnswerStoreError) as info,
    ):
        store.save(user_b, SECRET_QUESTION, _answer())
    error = info.value
    assert (error.operation, error.sqlstate) == ("save", FOREIGN_KEY_VIOLATION)
    assert error.__cause__ is None
    assert error.__suppress_context__ is True
    for text in (str(error), caplog.text):
        assert SECRET_QUESTION not in text
        assert SECRET_QUOTE not in text
    assert f"operation=save sqlstate={FOREIGN_KEY_VIOLATION}" in caplog.text
    for tenant in (tenant_a, tenant_b):
        assert world.count(tenant, "answer") == 0
        assert world.count(tenant, "citation") == 0


def test_a_failed_citation_insert_rolls_back_the_answer(
    store: PostgresAnswerStore, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The validator would reject this input first. Skip it to reach the database CHECK.
    monkeypatch.setattr("plugins.relational_db.answers.validate_answer", lambda *_, **__: None)
    tenant, (user,) = world.tenant()
    bad = Answer(citations=(_citation(0, law="x" * 201),), confidence=0.9, notice=NOTICE)
    with tenant_context(tenant), pytest.raises(AnswerStoreError) as info:
        store.save(user, SECRET_QUESTION, bad)
    assert info.value.sqlstate == "23514"
    assert world.count(tenant, "answer") == 0


# --- leak test 6 ------------------------------------------------------------------------


@pytest.mark.parametrize("empty", [None, ""], ids=["none", "empty"])
def test_6_save_without_a_tenant_raises_and_writes_nothing(
    store: PostgresAnswerStore, world: World, empty: str | None
) -> None:
    tenant, (user,) = world.tenant()
    with tenant_context(empty), pytest.raises(PrincipalRequiredError):
        store.save(user, SECRET_QUESTION, _answer())
    assert world.count(tenant, "answer") == 0
    assert world.count(tenant, "citation") == 0


# --- leak test 7 ------------------------------------------------------------------------


def test_7_get_with_the_id_of_another_user_of_the_tenant_is_none(
    store: PostgresAnswerStore, world: World
) -> None:
    tenant, (user_1, user_2) = world.tenant(users=2)
    saved = _save(store, tenant, user_1)
    with tenant_context(tenant):
        assert store.get(saved.id, user_2) is None
        assert store.list_for_user(user_2) == []
        assert store.get(saved.id, user_1) is not None


def test_purge_expired_runs_through_the_function(store: PostgresAnswerStore, world: World) -> None:
    tenant, (user,) = world.tenant()
    _save(store, tenant, user)
    assert store.purge_expired(30, 10) >= 0
    assert world.count(tenant, "answer") == 1  # a fresh answer is never purged


def test_purge_expired_maps_a_bad_argument_to_the_store_error(store: PostgresAnswerStore) -> None:
    with pytest.raises(AnswerStoreError) as info:
        store.purge_expired(29, 10)
    assert (info.value.operation, info.value.sqlstate) == ("purge_expired", "22023")


# --- leak test 14 -----------------------------------------------------------------------


def test_14_a_store_on_a_fresh_engine_registers_the_rls_hook(
    scratch: ScratchDb, world: World
) -> None:
    tenant_a, (user_a,) = world.tenant()
    tenant_b, _ = world.tenant()
    fresh = create_engine(scratch.app_url, future=True)  # no apply_tenant_rls call
    try:
        fresh_store = PostgresAnswerStore(fresh)
        saved = _save(fresh_store, tenant_a, user_a)
        with tenant_context(tenant_a):
            assert fresh_store.get(saved.id, user_a) is not None
        with tenant_context(tenant_b):
            assert fresh_store.get(saved.id, user_a) is None
    finally:
        fresh.dispose()


def test_14_building_a_second_store_on_the_same_engine_keeps_the_hook(
    engine: Engine,
) -> None:
    from sqlalchemy import event

    from plugins.relational_db.postgres import _set_tenant_setting

    PostgresAnswerStore(engine)
    PostgresAnswerStore(engine)
    assert event.contains(engine, "begin", _set_tenant_setting)


def test_answer_store_accessor_saves_and_lists(world: World) -> None:
    from config.settings import get_settings
    from plugins.relational_db.postgres import PostgreSQLStore

    get_settings.cache_clear()
    tenant, (user,) = world.tenant()
    pg = PostgreSQLStore()
    try:
        accessor_store = pg.answer_store()
        saved = _save(accessor_store, tenant, user)
        with tenant_context(tenant):
            listed = accessor_store.list_for_user(user)
    finally:
        pg.close()
        get_settings.cache_clear()
    assert [item.id for item in listed] == [saved.id]


# --- delete one answer ------------------------------------------------------------------


def _procedure(engine: Engine) -> str:
    slug = f"p-{uuid.uuid4().hex[:10]}"
    step = {
        "key": "one",
        "text": "Go there",
        "source_url": "https://example.gov.pl/",
        "last_checked": "2026-12-01",
        "verify_with_office": "Call",
    }
    content = {"schema_version": 1, "slug": slug, "title": "T", "steps": [step]}
    PostgresProcedureRepository(engine).save(
        Procedure.model_validate(content), "admin", approved=True
    )
    return slug


def _save_for(store: PostgresAnswerStore, tenant: str, user: str, slug: str | None) -> uuid.UUID:
    procedure = None if slug is None else ProcedureRef(slug, 1)
    with tenant_context(tenant):
        return store.save(user, SECRET_QUESTION, _answer(), procedure=procedure).id


def _tick_step(engine: Engine, tenant: str, user: str, slug: str) -> None:
    with tenant_context(tenant):
        assert PostgresProgressStore(engine).confirm(user, slug, "one", 1)


def _ticked(engine: Engine, tenant: str, user: str) -> set[str]:
    with tenant_context(tenant):
        return set(PostgresProgressStore(engine).list_for_user(user))


def test_delete_removes_the_answer_and_keeps_ticks_until_the_last_one(
    store: PostgresAnswerStore, engine: Engine, world: World
) -> None:
    tenant, (user,) = world.tenant()
    slug = _procedure(engine)
    first = _save_for(store, tenant, user, slug)
    second = _save_for(store, tenant, user, slug)
    _tick_step(engine, tenant, user, slug)

    with tenant_context(tenant):
        assert store.delete(first, user) is True
        assert store.get(first, user) is None
        assert store.delete(first, user) is False
    assert world.count(tenant, "citation") == 2
    assert _ticked(engine, tenant, user) == {slug}

    with tenant_context(tenant):
        assert store.delete(second, user) is True
    assert world.count(tenant, "answer") == 0
    assert world.count(tenant, "citation") == 0
    assert _ticked(engine, tenant, user) == set()


def test_delete_of_an_answer_without_a_procedure_keeps_all_ticks(
    store: PostgresAnswerStore, engine: Engine, world: World
) -> None:
    tenant, (user,) = world.tenant()
    slug = _procedure(engine)
    _tick_step(engine, tenant, user, slug)
    answer = _save_for(store, tenant, user, None)

    with tenant_context(tenant):
        assert store.delete(answer, user) is True

    assert _ticked(engine, tenant, user) == {slug}


def test_another_user_and_another_tenant_delete_nothing(
    store: PostgresAnswerStore, engine: Engine, world: World
) -> None:
    tenant, (user, colleague) = world.tenant(users=2)
    other_tenant, (stranger,) = world.tenant()
    slug = _procedure(engine)
    answer = _save_for(store, tenant, user, slug)
    _save_for(store, tenant, colleague, slug)  # must not keep the user's ticks alive
    for who, where in ((user, tenant), (colleague, tenant), (stranger, other_tenant)):
        _tick_step(engine, where, who, slug)

    for who, where in ((colleague, tenant), (stranger, other_tenant), (user, other_tenant)):
        with tenant_context(where):
            assert store.delete(answer, who) is False
    with tenant_context(other_tenant):
        PostgresProgressStore(engine).clear(user, slug)
    with tenant_context(tenant):
        PostgresProgressStore(engine).clear(colleague, slug)
        assert store.get(answer, user) is not None
    assert _ticked(engine, tenant, user) == {slug}
    assert _ticked(engine, other_tenant, stranger) == {slug}

    with tenant_context(tenant):
        assert store.delete(answer, user) is True
    assert _ticked(engine, tenant, user) == set()
    assert _ticked(engine, other_tenant, stranger) == {slug}


def test_a_failed_tick_delete_keeps_the_answer(
    store: PostgresAnswerStore,
    engine: Engine,
    world: World,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tenant, (user,) = world.tenant()
    answer = _save_for(store, tenant, user, _procedure(engine))
    monkeypatch.setattr(
        "plugins.relational_db.answers.delete_ticks",
        lambda *a: sql_text("DELETE FROM no_such_table"),
    )

    with tenant_context(tenant):
        with pytest.raises(AnswerStoreError):
            store.delete(answer, user)
        assert store.get(answer, user) is not None


def test_delete_without_a_tenant_raises(store: PostgresAnswerStore) -> None:
    with pytest.raises(PrincipalRequiredError):
        store.delete(uuid.uuid4(), "u")

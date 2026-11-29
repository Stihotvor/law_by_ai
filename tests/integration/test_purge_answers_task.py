"""Celery purge task against the real store and PostgreSQL (answer-persistence T4).

Leak test 11 of the decision: 2500 expired answers across two tenants are deleted
in 3 calls; with the call cap set to 2 the task stops after 2000 rows and logs a
warning. A scratch database at head holds the data: the owner seeds the rows, the
task runs as ``lawbyai_app``. Skipped if PostgreSQL is unreachable.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from factories.scratch_db import ScratchDb, scratch_database, tenant_sql

from tasks import purge
from tasks.celery_app import PURGE_EXPIRED_ANSWERS, app

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("eager_celery")]

REPO_ROOT = Path(__file__).resolve().parents[2]
EXPIRED_PER_TENANT = 1250
OLD_DAYS = 400
INSERT_TENANT = "INSERT INTO tenants (id, name) VALUES (:id, 'purge task test')"
INSERT_USER = (
    "INSERT INTO users (id, tenant_id, email, password_hash, role, name, is_active) "
    "VALUES (:id, :tid, :email, 'h', 'user', '', true)"
)
INSERT_ANSWERS = (
    "INSERT INTO answer (id, tenant_id, user_id, question, kind, notice, created_at) "
    "SELECT gen_random_uuid(), :tid, :uid, 'q', 'no_reliable_answer', 'n', "
    "now() - make_interval(days => :age) - make_interval(secs => g) "
    "FROM generate_series(1, :n) AS g"
)
INSERT_CITATIONS = (
    "INSERT INTO citation (answer_id, tenant_id, position, source_url, quote, confidence) "
    "SELECT id, tenant_id, 0, 'https://example.gov.pl/x', 'quote', 0.5 FROM answer a "
    "WHERE NOT EXISTS (SELECT 1 FROM citation c WHERE c.answer_id = a.id)"
)
COUNT = "SELECT count(*) FROM {table}"


def _alembic_config() -> Config:
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(REPO_ROOT / "migrations"))
    return cfg


class Tenant:
    """A tenant with one user, made by the owner."""

    def __init__(self, db: ScratchDb) -> None:
        self.db = db
        self.id = f"t-{uuid.uuid4().hex[:10]}"
        self.user = f"u-{uuid.uuid4().hex[:10]}"
        tenant_sql(db.owner_url, self.id, INSERT_TENANT, id=self.id)
        email = f"{self.user}@x.pl"
        tenant_sql(db.owner_url, self.id, INSERT_USER, id=self.user, tid=self.id, email=email)

    def add(self, count: int, age: int) -> None:
        """Insert *count* answers *age* days old, each with one citation."""
        params = {"tid": self.id, "uid": self.user, "age": age, "n": count}
        tenant_sql(self.db.owner_url, self.id, INSERT_ANSWERS, **params)
        tenant_sql(self.db.owner_url, self.id, INSERT_CITATIONS)

    def count(self, table: str) -> int:
        rows = tenant_sql(self.db.owner_url, self.id, COUNT.format(table=table))
        return int(rows[0][0])


@pytest.fixture
def scratch() -> Iterator[ScratchDb]:
    """Throwaway database at head; the env URLs point at it for the task."""
    with scratch_database("ansprg") as db, pytest.MonkeyPatch.context() as mp:
        mp.setenv("POSTGRES_URL", db.app_url)
        mp.setenv("POSTGRES_OWNER_URL", db.owner_url)
        mp.setenv("ANSWER_RETENTION_DAYS", "90")
        command.upgrade(_alembic_config(), "head")
        yield db


@pytest.fixture
def pair(scratch: ScratchDb) -> tuple[Tenant, Tenant]:
    a, b = Tenant(scratch), Tenant(scratch)
    for tenant in (a, b):
        tenant.add(EXPIRED_PER_TENANT, OLD_DAYS)
    return a, b


def _counts(pair: tuple[Tenant, Tenant], table: str) -> tuple[int, int]:
    return pair[0].count(table), pair[1].count(table)


def test_11_task_deletes_all_expired_answers_in_three_calls(
    pair: tuple[Tenant, Tenant], monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[int] = []
    real = purge.PostgresAnswerStore.purge_expired

    def counting(self: purge.PostgresAnswerStore, days: int, batch: int) -> int:
        deleted = real(self, days, batch)
        calls.append(deleted)
        return deleted

    monkeypatch.setattr(purge.PostgresAnswerStore, "purge_expired", counting)

    result = app.tasks[PURGE_EXPIRED_ANSWERS].delay().get()

    assert result == {"deleted": 2 * EXPIRED_PER_TENANT}
    assert calls == [1000, 1000, 500]
    assert _counts(pair, "answer") == (0, 0)
    assert _counts(pair, "citation") == (0, 0)


def test_11_task_keeps_fresh_answers(pair: tuple[Tenant, Tenant]) -> None:
    pair[0].add(3, 1)
    pair[1].add(2, 1)

    result = app.tasks[PURGE_EXPIRED_ANSWERS].delay().get()

    assert result == {"deleted": 2 * EXPIRED_PER_TENANT}
    assert _counts(pair, "answer") == (3, 2)
    assert _counts(pair, "citation") == (3, 2)


def test_11_call_cap_stops_after_two_calls_with_a_warning(
    pair: tuple[Tenant, Tenant],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setattr(purge, "MAX_CALLS", 2)

    with caplog.at_level(logging.WARNING, logger=purge.__name__):
        result = app.tasks[PURGE_EXPIRED_ANSWERS].delay().get()

    assert result == {"deleted": 2000}
    assert sum(_counts(pair, "answer")) == 500
    assert "call cap" in caplog.text

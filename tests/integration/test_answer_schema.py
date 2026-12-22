"""Answer and citation tables: RLS, grants, purge function and migration (answer-persistence T2).

Leak tests 2, 3, 4, 9, 10, 12 and 13 of the decision. A scratch database at head
holds the data tests: the owner ``lawbyai_owner`` sets up rows, every assertion
runs as ``lawbyai_app``. The migration round trip uses a second scratch database.
Skipped if PostgreSQL is unreachable.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from factories.scratch_db import ScratchDb, scratch_database, tenant_sql
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from data.autogen import AUTOGEN_COMPARE_OPTS
from data.models import Base
from plugins.relational_db import tenant_models  # noqa: F401  (registers the tables on Base)

pytestmark = pytest.mark.integration

REPO_ROOT = Path(__file__).resolve().parents[2]
PREVIOUS_REVISION = "11728fef4f4a"
ANSWER_REVISION = "e5a3c91d7b24"
PROCEDURE_REVISION = "21c909dd73e4"
INSUFFICIENT_PRIVILEGE = "42501"
FOREIGN_KEY_VIOLATION = "23503"
INVALID_PARAMETER = "22023"
CHECK_VIOLATION = "23514"

INSERT_TENANT = "INSERT INTO tenants (id, name) VALUES (:id, 'answer test')"
INSERT_USER = (
    "INSERT INTO users (id, tenant_id, email, password_hash, role, name, is_active) "
    "VALUES (:id, :tid, :email, 'h', 'user', '', true)"
)
INSERT_ANSWER = (
    "INSERT INTO answer (id, tenant_id, user_id, question, kind, confidence, notice, created_at) "
    "VALUES (:id, :tid, :uid, 'q?', 'answer', 0.5, 'notice', now() - make_interval(days => :age))"
)
INSERT_CITATION = (
    "INSERT INTO citation (answer_id, tenant_id, position, source_url, quote, confidence) "
    "VALUES (:aid, :tid, 0, 'https://example.gov.pl/', 'quote', 0.5)"
)
INSERT_ANSWER_NULL_CONFIDENCE = (
    "INSERT INTO answer (id, tenant_id, user_id, question, kind, confidence, notice) "
    "VALUES (:id, :tid, :uid, 'q?', 'answer', NULL, 'notice')"
)
INSERT_ANSWER_PROCEDURE = (
    "INSERT INTO answer "
    "(id, tenant_id, user_id, question, kind, confidence, notice, procedure_slug, "
    "procedure_revision) "
    "VALUES (:id, :tid, :uid, 'q?', :kind, :confidence, 'notice', :slug, :revision)"
)
COUNT = "SELECT count(*) FROM {table}"
CATALOG_TABLES = """
    SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity,
           (SELECT count(*) FROM pg_policy p WHERE p.polrelid = c.oid),
           (SELECT pg_get_expr(p.polqual, p.polrelid) FROM pg_policy p WHERE p.polrelid = c.oid),
           (SELECT pg_get_expr(p.polwithcheck, p.polrelid)
              FROM pg_policy p WHERE p.polrelid = c.oid)
    FROM pg_class c
    WHERE c.oid = ANY(ARRAY['public.answer'::regclass, 'public.citation'::regclass])
    ORDER BY c.relname
"""
CATALOG_FUNCTION = """
    SELECT p.prosecdef, p.proowner::regrole::text, p.proconfig, p.proacl::text
    FROM pg_proc p WHERE p.oid = 'public.purge_expired_answers(integer, integer)'::regprocedure
"""
POLICY_EXPRESSION = (
    "((tenant_id)::text = NULLIF(current_setting('app.current_tenant'::text, true), ''::text))"
)
EXPECTED_ACL = "{lawbyai_auth=X/lawbyai_auth,lawbyai_app=X/lawbyai_auth}"


def _alembic_config() -> Config:
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(REPO_ROOT / "migrations"))
    return cfg


def _sqlstate(error: DBAPIError) -> str | None:
    orig = error.orig
    return getattr(orig, "sqlstate", None) or getattr(orig, "pgcode", None)


def _scalar(url: str, tenant: str, sql: str, **params: Any) -> Any:
    return tenant_sql(url, tenant, sql, **params)[0][0]


@pytest.fixture(scope="module")
def scratch() -> Iterator[ScratchDb]:
    """Throwaway database at head, migrated by the owner; the env URLs point at it."""
    with scratch_database("ansch") as db, pytest.MonkeyPatch.context() as mp:
        mp.setenv("POSTGRES_URL", db.app_url)
        mp.setenv("POSTGRES_OWNER_URL", db.owner_url)
        command.upgrade(_alembic_config(), "head")
        yield db


class Tenant:
    """A tenant with one user, made by the owner."""

    def __init__(self, db: ScratchDb) -> None:
        self.db = db
        self.id = f"t-{uuid.uuid4().hex[:10]}"
        self.user = f"u-{uuid.uuid4().hex[:10]}"
        tenant_sql(db.owner_url, self.id, INSERT_TENANT, id=self.id)
        tenant_sql(
            db.owner_url, self.id, INSERT_USER, id=self.user, tid=self.id, email=f"{self.user}@x.pl"
        )

    def answer(self, *, age: int = 0, citation: bool = True) -> uuid.UUID:
        """Insert an answer (and one citation) as the owner; *age* is in days."""
        aid = uuid.uuid4()
        params = {"id": aid, "tid": self.id, "uid": self.user, "age": age}
        tenant_sql(self.db.owner_url, self.id, INSERT_ANSWER, **params)
        if citation:
            tenant_sql(self.db.owner_url, self.id, INSERT_CITATION, aid=aid, tid=self.id)
        return aid

    def count(self, table: str) -> int:
        """Rows of *table* that this tenant sees, counted as the owner."""
        return int(_scalar(self.db.owner_url, self.id, COUNT.format(table=table)))


@pytest.fixture
def pair(scratch: ScratchDb) -> tuple[Tenant, Tenant]:
    return Tenant(scratch), Tenant(scratch)


# --- leak tests 2, 3, 4 -------------------------------------------------------------


def test_2_empty_tenant_sees_nothing_and_cannot_insert(
    scratch: ScratchDb, pair: tuple[Tenant, Tenant]
) -> None:
    a, _ = pair
    aid = a.answer()
    assert a.count("answer") == 1
    for table in ("answer", "citation"):
        assert _scalar(scratch.app_url, "", COUNT.format(table=table)) == 0
    with pytest.raises(DBAPIError) as info:
        tenant_sql(scratch.app_url, "", INSERT_ANSWER, id=uuid.uuid4(), tid=a.id, uid=a.user, age=0)
    assert _sqlstate(info.value) == INSUFFICIENT_PRIVILEGE
    with pytest.raises(DBAPIError) as info:
        tenant_sql(scratch.app_url, "", INSERT_CITATION, aid=aid, tid=a.id)
    assert _sqlstate(info.value) == INSUFFICIENT_PRIVILEGE


def test_3_cannot_write_a_row_of_another_tenant(
    scratch: ScratchDb, pair: tuple[Tenant, Tenant]
) -> None:
    a, b = pair
    aid = a.answer()
    with pytest.raises(DBAPIError) as info:
        tenant_sql(
            scratch.app_url, a.id, INSERT_ANSWER, id=uuid.uuid4(), tid=b.id, uid=b.user, age=0
        )
    assert _sqlstate(info.value) == INSUFFICIENT_PRIVILEGE
    with pytest.raises(DBAPIError) as info:
        tenant_sql(scratch.app_url, a.id, INSERT_CITATION, aid=aid, tid=b.id)
    assert _sqlstate(info.value) == INSUFFICIENT_PRIVILEGE
    assert b.count("answer") == 0
    assert b.count("citation") == 0


def test_4_composite_fk_rejects_citation_on_another_tenants_answer(
    scratch: ScratchDb, pair: tuple[Tenant, Tenant]
) -> None:
    a, b = pair
    aid = a.answer(citation=False)
    with pytest.raises(DBAPIError) as info:
        tenant_sql(scratch.app_url, b.id, INSERT_CITATION, aid=aid, tid=b.id)
    assert _sqlstate(info.value) == FOREIGN_KEY_VIOLATION
    assert a.count("citation") == 0


def test_answer_kind_requires_confidence(scratch: ScratchDb, pair: tuple[Tenant, Tenant]) -> None:
    a, _ = pair
    with pytest.raises(DBAPIError) as info:
        tenant_sql(
            scratch.app_url,
            a.id,
            INSERT_ANSWER_NULL_CONFIDENCE,
            id=uuid.uuid4(),
            tid=a.id,
            uid=a.user,
        )
    assert _sqlstate(info.value) == CHECK_VIOLATION
    assert a.count("answer") == 0


# --- procedure columns: CHECK constraints (answer-procedure-revision T1) ------------


def _insert_procedure_answer(
    scratch: ScratchDb,
    tenant: Tenant,
    *,
    kind: str = "answer",
    confidence: float | None = 0.5,
    slug: str | None = "my-slug",
    revision: int | None = 1,
) -> None:
    tenant_sql(
        scratch.app_url,
        tenant.id,
        INSERT_ANSWER_PROCEDURE,
        id=uuid.uuid4(),
        tid=tenant.id,
        uid=tenant.user,
        kind=kind,
        confidence=confidence,
        slug=slug,
        revision=revision,
    )


def test_ck_answer_procedure_rejects_only_slug_set(
    scratch: ScratchDb, pair: tuple[Tenant, Tenant]
) -> None:
    a, _ = pair
    with pytest.raises(DBAPIError) as info:
        _insert_procedure_answer(scratch, a, slug="my-slug", revision=None)
    assert _sqlstate(info.value) == CHECK_VIOLATION
    assert a.count("answer") == 0


def test_ck_answer_procedure_rejects_pair_with_a_refusal(
    scratch: ScratchDb, pair: tuple[Tenant, Tenant]
) -> None:
    a, _ = pair
    with pytest.raises(DBAPIError) as info:
        _insert_procedure_answer(
            scratch, a, kind="no_reliable_answer", confidence=None, slug="my-slug", revision=1
        )
    assert _sqlstate(info.value) == CHECK_VIOLATION
    assert a.count("answer") == 0


def test_ck_answer_procedure_slug_rejects_non_kebab(
    scratch: ScratchDb, pair: tuple[Tenant, Tenant]
) -> None:
    a, _ = pair
    with pytest.raises(DBAPIError) as info:
        _insert_procedure_answer(scratch, a, slug="Not-Kebab", revision=1)
    assert _sqlstate(info.value) == CHECK_VIOLATION
    assert a.count("answer") == 0


def test_ck_answer_procedure_revision_rejects_zero(
    scratch: ScratchDb, pair: tuple[Tenant, Tenant]
) -> None:
    a, _ = pair
    with pytest.raises(DBAPIError) as info:
        _insert_procedure_answer(scratch, a, slug="my-slug", revision=0)
    assert _sqlstate(info.value) == CHECK_VIOLATION
    assert a.count("answer") == 0


# --- leak test 9: no UPDATE, TRUNCATE or citation DELETE -----------------------------


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE answer SET question = 'x'",
        "UPDATE citation SET quote = 'x'",
        "TRUNCATE answer",
        "TRUNCATE citation",
        "DELETE FROM citation",
    ],
    ids=["update_answer", "update_citation", "truncate_answer", "truncate_citation", "delete_cit"],
)
def test_9_app_role_cannot_change_or_truncate(
    scratch: ScratchDb, pair: tuple[Tenant, Tenant], sql: str
) -> None:
    a, _ = pair
    a.answer()
    with pytest.raises(DBAPIError) as info:
        tenant_sql(scratch.app_url, a.id, sql)
    assert _sqlstate(info.value) == INSUFFICIENT_PRIVILEGE
    assert a.count("answer") == 1
    assert a.count("citation") == 1


def test_9_app_delete_of_an_answer_cascades_to_citations(
    scratch: ScratchDb, pair: tuple[Tenant, Tenant]
) -> None:
    a, b = pair
    a.answer()
    b.answer()
    tenant_sql(scratch.app_url, a.id, "DELETE FROM answer")
    assert (a.count("answer"), a.count("citation")) == (0, 0)
    assert (b.count("answer"), b.count("citation")) == (1, 1)


# --- leak test 10: purge function ----------------------------------------------------


def _purge(url: str, *args: int) -> int:
    marks = ", ".join(f":p{i}" for i in range(len(args)))
    params = {f"p{i}": value for i, value in enumerate(args)}
    return int(_scalar(url, "", f"SELECT public.purge_expired_answers({marks})", **params))


def test_10_purge_deletes_old_rows_in_every_tenant(
    scratch: ScratchDb, pair: tuple[Tenant, Tenant]
) -> None:
    a, b = pair
    for tenant in (a, b):
        tenant.answer(age=31)
        tenant.answer(age=1)
    assert _purge(scratch.app_url, 30) >= 2
    for tenant in (a, b):
        assert (tenant.count("answer"), tenant.count("citation")) == (1, 1)


@pytest.mark.parametrize("args", [(29,), (30, 0), (30, 10001)])
def test_10_purge_refuses_bad_arguments(
    scratch: ScratchDb, pair: tuple[Tenant, Tenant], args: tuple[int, ...]
) -> None:
    a, _ = pair
    a.answer(age=400)
    with pytest.raises(DBAPIError) as info:
        _purge(scratch.app_url, *args)
    assert _sqlstate(info.value) == INVALID_PARAMETER
    assert a.count("answer") == 1


# --- leak test 12: catalog ------------------------------------------------------------


def test_12_catalog_rls_and_function(scratch: ScratchDb) -> None:
    rows = tenant_sql(scratch.app_url, "", CATALOG_TABLES)
    assert [row[0] for row in rows] == ["answer", "citation"]
    for _name, enabled, forced, policies, using, check in map(tuple, rows):
        assert (enabled, forced, policies) == (True, True, 1)
        assert using == POLICY_EXPRESSION
        assert check == POLICY_EXPRESSION
    secdef, owner, config, acl = tuple(tenant_sql(scratch.app_url, "", CATALOG_FUNCTION)[0])
    assert secdef is True
    assert owner == "lawbyai_auth"
    assert sorted(config) == ["lock_timeout=5s", "search_path=pg_catalog, pg_temp"]
    assert acl == EXPECTED_ACL


# --- procedure columns: constraints are validated, not just added NOT VALID --------

PROCEDURE_CONSTRAINTS_VALIDATED = """
    SELECT conname, convalidated FROM pg_constraint
    WHERE conrelid = 'public.answer'::regclass
      AND conname IN ('ck_answer_procedure', 'ck_answer_procedure_slug',
                       'ck_answer_procedure_revision')
"""


def test_procedure_constraints_are_validated(scratch: ScratchDb) -> None:
    rows = tenant_sql(scratch.app_url, "", PROCEDURE_CONSTRAINTS_VALIDATED)
    assert len(rows) == 3
    for _name, validated in map(tuple, rows):
        assert validated is True


# --- leak test 13: migration ------------------------------------------------------------


def _tables(url: str) -> int:
    sql = "SELECT count(*) FROM pg_class WHERE relkind = 'r' AND relname IN ('answer', 'citation')"
    return int(_scalar(url, "", sql))


@pytest.fixture
def migrating(monkeypatch: pytest.MonkeyPatch) -> Iterator[ScratchDb]:
    """Scratch database at the previous revision; the env URLs point at it."""
    with scratch_database("ansmig") as db:
        monkeypatch.setenv("POSTGRES_URL", db.app_url)
        monkeypatch.setenv("POSTGRES_OWNER_URL", db.owner_url)
        command.upgrade(_alembic_config(), PREVIOUS_REVISION)
        yield db


def test_13_round_trip_and_no_metadata_difference(migrating: ScratchDb) -> None:
    cfg = _alembic_config()
    command.upgrade(cfg, "head")
    assert _tables(migrating.app_url) == 2
    engine = create_engine(migrating.app_url, future=True)
    try:
        with engine.connect() as conn:
            context = MigrationContext.configure(conn, opts=dict(AUTOGEN_COMPARE_OPTS))
            assert compare_metadata(context, Base.metadata) == []
    finally:
        engine.dispose()
    command.downgrade(cfg, f"{ANSWER_REVISION}-1")
    assert _tables(migrating.app_url) == 0
    command.upgrade(cfg, "head")
    assert _tables(migrating.app_url) == 2


def test_13_downgrade_with_a_stored_answer_raises_and_keeps_tables(migrating: ScratchDb) -> None:
    cfg = _alembic_config()
    command.upgrade(cfg, "head")
    tenant = Tenant(migrating)
    tenant.answer()
    with pytest.raises(RuntimeError, match="answer holds 1 rows"):
        command.downgrade(cfg, f"{ANSWER_REVISION}-1")
    assert _tables(migrating.app_url) == 2
    assert tenant.count("answer") == 1
    force = "SELECT relforcerowsecurity FROM pg_class WHERE relname = 'answer'"
    assert _scalar(migrating.app_url, "", force) is True


def test_13_upgrade_stops_when_a_prerequisite_fails(migrating: ScratchDb) -> None:
    owner = create_engine(migrating.owner_url, future=True)
    try:
        with owner.begin() as conn:
            conn.execute(text("ALTER TABLE public.tenants NO FORCE ROW LEVEL SECURITY"))
        with pytest.raises(RuntimeError, match=r"prerequisites not met.*tenants"):
            command.upgrade(_alembic_config(), "head")
    finally:
        owner.dispose()
    assert _tables(migrating.app_url) == 0


# --- procedure columns: successful downgrade restores FORCE RLS --------------------

FORCE_RLS_SQL = "SELECT relforcerowsecurity FROM pg_class WHERE relname = 'answer'"


def test_procedure_downgrade_restores_force_rls_and_still_blocks_cross_tenant(
    migrating: ScratchDb,
) -> None:
    """With no row holding a procedure, downgrading just this revision is reversible.

    FORCE RLS comes back and the answer_isolation policy still blocks a
    cross-tenant read and write afterward.
    """
    cfg = _alembic_config()
    command.upgrade(cfg, "head")
    tenant = Tenant(migrating)
    tenant.answer()
    assert _scalar(migrating.app_url, "", FORCE_RLS_SQL) is True

    command.downgrade(cfg, f"{PROCEDURE_REVISION}-1")

    assert _scalar(migrating.app_url, "", FORCE_RLS_SQL) is True
    assert _scalar(migrating.app_url, "", COUNT.format(table="answer")) == 0
    with pytest.raises(DBAPIError) as info:
        tenant_sql(
            migrating.app_url,
            "",
            INSERT_ANSWER,
            id=uuid.uuid4(),
            tid=tenant.id,
            uid=tenant.user,
            age=0,
        )
    assert _sqlstate(info.value) == INSUFFICIENT_PRIVILEGE

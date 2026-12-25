"""Tenant leak tests: ADR-0003 acceptance proof (issue #103).

Canonical cross-tenant leak proof for every PostgreSQL table that carries row
level security: ``tenants``, ``users``, ``admin_action_audit``,
``failed_tasks``, ``answer``, ``citation``, ``document_review_audit`` and
``procedure_progress``. For each: tenant A reads only its own row, a write of A
against a tenant-B row either changes 0 rows (RLS filters it) or is denied by a missing
grant, and an insert stamped with
tenant B is rejected by RLS. A completeness test keeps this list, and each
table's read/write test functions, in step with the schema, so a later task
that adds a tenant-owned table with RLS must add its own case here, not just
a name. ``legal_document`` has its own cases: a NULL-tenant row is shared, so the "no tenant
sees zero rows" rule does not hold, and RLS is enabled but not forced, because owner
migrations must reach every row.

This file is the acceptance proof, not the edge-case suite: migration round
trips, ``auth_lookup_user``, retention/purge jobs and the application-level
tenant guard on ``legal_document`` are already covered by
``test_rls_hardening.py``, ``test_failed_tasks.py``, ``test_answer_store.py``,
``test_progress_store.py`` and ``tests/integration/plugins/test_postgres_tenant_guard.py``.

Runs as ``lawbyai_app`` against a module-scoped scratch database at head.
Skipped if PostgreSQL is unreachable.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from factories.scratch_db import ScratchDb, scratch_database, tenant_sql
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

pytestmark = [pytest.mark.integration, pytest.mark.security]

REPO_ROOT = Path(__file__).resolve().parents[2]
# Every table the schema currently grants tenant-scoped RLS. A later task that
# adds one more must add its own case below and extend this tuple, or
# test_every_tenant_owned_table_is_in_this_file fails.
RLS_TABLES = (
    "tenants",
    "users",
    "admin_action_audit",
    "failed_tasks",
    "answer",
    "citation",
    "procedure_progress",
    "document_review_audit",
)
# Each RLS table mapped to the names of its read- and write-isolation test functions below.
# test_every_tenant_owned_table_is_in_this_file checks this registry, not just RLS_TABLES, so
# a table added to that tuple without a real case here fails loudly instead of riding free on
# the no-tenant-set/empty-tenant tests (which are parametrized over RLS_TABLES and so cover a
# new name on their own).
TABLE_TEST_CASES: dict[str, tuple[str, str]] = {
    "tenants": ("test_tenants_read_isolation", "test_tenants_write_isolation"),
    "users": ("test_users_read_isolation", "test_users_write_isolation"),
    "admin_action_audit": (
        "test_admin_action_audit_read_isolation",
        "test_admin_action_audit_write_isolation",
    ),
    "failed_tasks": ("test_failed_tasks_read_isolation", "test_failed_tasks_write_isolation"),
    "answer": ("test_answer_read_isolation", "test_answer_write_isolation"),
    "citation": ("test_citation_read_isolation", "test_citation_write_isolation"),
    "procedure_progress": (
        "test_procedure_progress_read_isolation",
        "test_procedure_progress_write_isolation",
    ),
    "document_review_audit": (
        "test_document_review_audit_read_isolation",
        "test_document_review_audit_write_isolation",
    ),
}

CATALOG_TABLES_SQL = """
    SELECT c.relname
    FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
    WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p')
      AND (c.relname = 'tenants' OR EXISTS (
            SELECT 1 FROM pg_attribute a
            WHERE a.attrelid = c.oid AND a.attname = 'tenant_id' AND NOT a.attisdropped))
      AND c.relname NOT IN ('legal_document', 'legal_document_duplicate')
"""
RLS_STATE_SQL = """
    SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity
    FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
    WHERE n.nspname = 'public' AND c.relname = ANY(:names)
"""
POLICY_COUNT_SQL = """
    SELECT c.relname, count(p.polname)
    FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
    LEFT JOIN pg_policy p ON p.polrelid = c.oid
    WHERE n.nspname = 'public' AND c.relname = ANY(:names)
    GROUP BY c.relname
"""
ROLE_IDENTITY_SQL = "SELECT current_user, rolbypassrls FROM pg_roles WHERE rolname = current_user"
INSERT_DOCUMENT = (
    "INSERT INTO legal_document (id, title, content, source, source_url, source_url_norm, "
    "last_updated, is_processed, tenant_id) VALUES (CAST(:id AS varchar), 'leak', 'body', 'test', "
    "'https://example.invalid/leak/' || CAST(:id AS varchar), "
    "'https://example.invalid/leak/' || CAST(:id AS varchar), "
    "now(), false, :tid)"
)
# The hash of the text 'body' that INSERT_DOCUMENT writes.
APPROVE_DOCUMENT = (
    "SELECT public.approve_document(:id, NULL, 'admin@x.pl', "
    "encode(sha256(convert_to('body', 'UTF8')), 'hex'))"
)
UPDATE_DOCUMENT = "UPDATE legal_document SET title = 'x' WHERE id = :v RETURNING id"
DELETE_DOCUMENT = "DELETE FROM legal_document WHERE id = :v RETURNING id"
MOVE_DOCUMENT = "UPDATE legal_document SET tenant_id = :to WHERE id = :v"
COUNT_DOCUMENT = "SELECT count(*) FROM legal_document WHERE id = :v"
INSERT_REVIEW = (
    "INSERT INTO document_review_audit (document_id, tenant_id, action, actor) "
    "VALUES ('d', :tid, 'approve', 'a@x.pl')"
)
INSERT_CHUNK = (
    "INSERT INTO chunk (document_id, position, start_offset, end_offset, text, source_url, "
    "search_vector) VALUES (:id, :pos, 0, 3, 'abc', 'https://example.invalid/d', '')"
)
COUNT_CHUNK = "SELECT count(*) FROM chunk WHERE document_id = :v"
UPDATE_CHUNK = "UPDATE chunk SET area = 'taxes' WHERE document_id = :v RETURNING document_id"
DELETE_CHUNK = "DELETE FROM chunk WHERE document_id = :v RETURNING document_id"
INSERT_VERSION = (
    "INSERT INTO document_version (document_id, number, content_hash, commit_id, created_at) "
    "VALUES (:v, 1, repeat('a', 64), repeat('b', 40), now())"
)
COUNT_VERSION = "SELECT count(*) FROM document_version WHERE document_id = :v"
UPDATE_REVIEW = "UPDATE document_review_audit SET actor = 'x' WHERE document_id = :v"
DELETE_REVIEW = "DELETE FROM document_review_audit WHERE document_id = :v"

INSERT_TENANT = "INSERT INTO tenants (id, name) VALUES (:id, 'leak test')"
INSERT_USER = (
    "INSERT INTO users (id, tenant_id, email, password_hash, role, name, is_active) "
    "VALUES (:id, :tid, :email, 'h', 'user', '', true)"
)
INSERT_AUDIT = (
    "INSERT INTO admin_action_audit (tenant_id, actor_id, action, target_id) "
    "VALUES (:tid, :actor, 'create_user', :target) RETURNING id"
)
INSERT_FAILED_TASK = (
    "INSERT INTO failed_tasks (task_id, task_name, tenant_id, args, error_class, reason_code) "
    "VALUES (:task_id, 'fetch_document', :tid, '{}'::jsonb, 'Boom', 'permanent')"
)
INSERT_ANSWER = (
    "INSERT INTO answer (id, tenant_id, user_id, question, kind, confidence, notice) "
    "VALUES (:id, :tid, :uid, 'q', 'answer', 0.9, 'n') RETURNING id"
)
INSERT_CITATION = (
    "INSERT INTO citation (answer_id, tenant_id, position, source_url, quote, confidence) "
    "VALUES (:aid, :tid, 0, 'https://example.invalid/', 'q', 0.9)"
)
# Second citation, for the cross-tenant insert-rejected case (position 0 is taken by the seed).
INSERT_CITATION_2 = INSERT_CITATION.replace(":aid, :tid, 0,", ":aid, :tid, 1,")
# Third citation, for the composite-FK-mismatch case.
INSERT_CITATION_3 = INSERT_CITATION.replace(":aid, :tid, 0,", ":aid, :tid, 2,")
# procedure is a shared table: both tenants tick a step of the same row.
INSERT_PROCEDURE = (
    "INSERT INTO procedure (slug, title, schema_version, revision) "
    "VALUES (:slug, 't', 1, 1) ON CONFLICT (slug) DO NOTHING"
)
INSERT_PROGRESS = (
    "INSERT INTO procedure_progress (tenant_id, user_id, procedure_id, step_key, revision) "
    "SELECT :tid, :uid, id, :step, 1 FROM procedure WHERE slug = :slug"
)

UPDATE_TENANT = "UPDATE tenants SET name = 'x' WHERE id = :v RETURNING id"
DELETE_TENANT = "DELETE FROM tenants WHERE id = :v RETURNING id"
UPDATE_USER = "UPDATE users SET name = 'x' WHERE id = :v RETURNING id"
DELETE_USER = "DELETE FROM users WHERE id = :v RETURNING id"
UPDATE_AUDIT = "UPDATE admin_action_audit SET action = 'deactivate_user' WHERE id = :v"
DELETE_AUDIT = "DELETE FROM admin_action_audit WHERE id = :v"
UPDATE_FAILED_TASK = (
    "UPDATE failed_tasks SET state = 'requeued', retried_at = now() "
    "WHERE task_id = :v RETURNING task_id"
)
DELETE_FAILED_TASK = "DELETE FROM failed_tasks WHERE task_id = :v"
UPDATE_ANSWER = "UPDATE answer SET notice = 'x' WHERE id = :v"
DELETE_ANSWER = "DELETE FROM answer WHERE id = :v RETURNING id"
UPDATE_CITATION = "UPDATE citation SET quote = 'x' WHERE answer_id = :v"
DELETE_CITATION = "DELETE FROM citation WHERE answer_id = :v"
UPDATE_PROGRESS = "UPDATE procedure_progress SET revision = 2 WHERE user_id = :v"
DELETE_PROGRESS = "DELETE FROM procedure_progress WHERE user_id = :v RETURNING user_id"

SLUG = "tenant-leak"


def _alembic_config() -> Config:
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(REPO_ROOT / "migrations"))
    return cfg


def _hex() -> str:
    return uuid.uuid4().hex[:10]


@pytest.fixture(scope="module")
def scratch() -> Iterator[ScratchDb]:
    """Throwaway database at head, migrated by the owner."""
    with scratch_database("tleak") as db, pytest.MonkeyPatch.context() as mp:
        mp.setenv("POSTGRES_URL", db.app_url)
        mp.setenv("POSTGRES_OWNER_URL", db.owner_url)
        command.upgrade(_alembic_config(), "head")
        yield db


@dataclass(frozen=True)
class TenantRows:
    """One tenant with one row in every RLS-protected table it owns."""

    tenant: str
    user: str
    audit_id: int
    task_id: str
    answer_id: uuid.UUID
    document_id: str


@dataclass(frozen=True)
class World:
    """Two tenants, A and B, each seeded the same way."""

    a: TenantRows
    b: TenantRows


def _seed_tenant(owner_url: str, tenant: str) -> TenantRows:
    """As the owner: make *tenant* and one row in every RLS table it owns."""
    uid = f"u-{_hex()}"
    task_id = f"ft-{_hex()}"
    tenant_sql(owner_url, tenant, INSERT_TENANT, id=tenant)
    tenant_sql(owner_url, tenant, INSERT_USER, id=uid, tid=tenant, email=f"{uid}@x.pl")
    audit_rows = tenant_sql(owner_url, tenant, INSERT_AUDIT, tid=tenant, actor=uid, target=uid)
    audit_id = int(audit_rows[0][0])
    tenant_sql(owner_url, tenant, INSERT_FAILED_TASK, task_id=task_id, tid=tenant)
    answer_rows = tenant_sql(owner_url, tenant, INSERT_ANSWER, id=uuid.uuid4(), tid=tenant, uid=uid)
    # psycopg adapts a uuid column to/from uuid.UUID; keep it native, never str(), so a later
    # bind against answer.id or citation.answer_id is not sent with an explicit text OID
    # (which Postgres would then refuse to compare against uuid with "operator does not exist").
    answer_id: uuid.UUID = answer_rows[0][0]
    tenant_sql(owner_url, tenant, INSERT_CITATION, aid=answer_id, tid=tenant)
    tenant_sql(owner_url, tenant, INSERT_PROCEDURE, slug=SLUG)
    tenant_sql(owner_url, tenant, INSERT_PROGRESS, tid=tenant, uid=uid, step="one", slug=SLUG)
    document_id = str(uuid.uuid4())
    tenant_sql(owner_url, tenant, INSERT_DOCUMENT, id=document_id, tid=tenant)
    return TenantRows(
        tenant=tenant,
        user=uid,
        audit_id=audit_id,
        task_id=task_id,
        answer_id=answer_id,
        document_id=document_id,
    )


@pytest.fixture(scope="module")
def world(scratch: ScratchDb) -> World:
    tag = _hex()
    seeded = World(
        a=_seed_tenant(scratch.owner_url, f"tla-{tag}"),
        b=_seed_tenant(scratch.owner_url, f"tlb-{tag}"),
    )
    for rows in (seeded.a, seeded.b):
        tenant_sql(scratch.app_url, rows.tenant, APPROVE_DOCUMENT, id=rows.document_id)
    return seeded


def _count(url: str, tenant: str, sql: str, **params: Any) -> int:
    return int(tenant_sql(url, tenant, sql, **params)[0][0])


def _unset_tenant_rows(url: str, sql: str, **params: Any) -> list[Any]:
    """Run *sql* as the app with ``app.current_tenant`` never set on the connection."""
    engine = create_engine(url, future=True)
    try:
        with engine.begin() as conn:
            result = conn.execute(text(sql), params)
            return list(result.all()) if result.returns_rows else []
    finally:
        engine.dispose()


def _assert_filtered(url: str, tenant: str, sql: str, **params: Any) -> None:
    """The statement runs (privilege granted) but RLS matches 0 rows."""
    assert tenant_sql(url, tenant, sql, **params) == []


def _assert_denied(url: str, tenant: str, sql: str, **params: Any) -> None:
    """The role has no grant for the statement at all."""
    with pytest.raises(DBAPIError, match="permission denied"):
        tenant_sql(url, tenant, sql, **params)


def _assert_rls_rejected(url: str, tenant: str, sql: str, **params: Any) -> None:
    """The insert is privileged but violates the tenant-only WITH CHECK clause."""
    with pytest.raises(DBAPIError, match="row-level security"):
        tenant_sql(url, tenant, sql, **params)


# --- schema completeness and role identity --------------------------------------------


def test_every_tenant_owned_table_is_in_this_file(scratch: ScratchDb) -> None:
    """Scenario: completeness. A new RLS table must get real read/write cases, or this fails."""
    found = {row[0] for row in tenant_sql(scratch.app_url, "", CATALOG_TABLES_SQL)}
    assert found == set(RLS_TABLES) == set(TABLE_TEST_CASES)
    missing = {
        table: [name for name in cases if name not in globals()]
        for table, cases in TABLE_TEST_CASES.items()
    }
    assert not any(missing.values()), missing


def test_app_role_cannot_read_the_duplicate_archive(scratch: ScratchDb) -> None:
    """The archive holds rows of every tenant and has no RLS: only the owner may touch it."""
    rows = tenant_sql(
        scratch.app_url,
        "",
        "SELECT p FROM unnest(ARRAY['SELECT', 'INSERT', 'UPDATE', 'DELETE', 'TRUNCATE']) AS p "
        "WHERE has_table_privilege('lawbyai_app', 'public.legal_document_duplicate', p)",
    )
    assert rows == []


def test_every_rls_table_is_enabled_forced_and_has_a_policy(scratch: ScratchDb) -> None:
    """Behaviour-only checks can't catch a dropped FORCE: read it from the catalog."""
    names = list(RLS_TABLES)
    state_rows = tenant_sql(scratch.app_url, "", RLS_STATE_SQL, names=names)
    state = {row[0]: (row[1], row[2]) for row in (tuple(r) for r in state_rows)}
    assert state == dict.fromkeys(RLS_TABLES, (True, True))
    policy_rows = tenant_sql(scratch.app_url, "", POLICY_COUNT_SQL, names=names)
    counts = {row[0]: row[1] for row in (tuple(r) for r in policy_rows)}
    assert all(counts.get(table, 0) >= 1 for table in RLS_TABLES)


def test_app_role_has_no_bypass(scratch: ScratchDb) -> None:
    """The most common way a leak-test suite passes for the wrong reason."""
    rows = tenant_sql(scratch.app_url, "", ROLE_IDENTITY_SQL)
    assert tuple(rows[0]) == ("lawbyai_app", False)


# --- read isolation ---------------------------------------------------------------------


def test_tenants_read_isolation(scratch: ScratchDb, world: World) -> None:
    sql = "SELECT count(*) FROM tenants WHERE id = :v"
    assert _count(scratch.app_url, world.a.tenant, sql, v=world.a.tenant) == 1
    assert _count(scratch.app_url, world.a.tenant, sql, v=world.b.tenant) == 0


def test_users_read_isolation(scratch: ScratchDb, world: World) -> None:
    sql = "SELECT count(*) FROM users WHERE id = :v"
    assert _count(scratch.app_url, world.a.tenant, sql, v=world.a.user) == 1
    assert _count(scratch.app_url, world.a.tenant, sql, v=world.b.user) == 0


def test_admin_action_audit_read_isolation(scratch: ScratchDb, world: World) -> None:
    sql = "SELECT count(*) FROM admin_action_audit WHERE id = :v"
    assert _count(scratch.app_url, world.a.tenant, sql, v=world.a.audit_id) == 1
    assert _count(scratch.app_url, world.a.tenant, sql, v=world.b.audit_id) == 0


def test_failed_tasks_read_isolation(scratch: ScratchDb, world: World) -> None:
    sql = "SELECT count(*) FROM failed_tasks WHERE task_id = :v"
    assert _count(scratch.app_url, world.a.tenant, sql, v=world.a.task_id) == 1
    assert _count(scratch.app_url, world.a.tenant, sql, v=world.b.task_id) == 0


def test_answer_read_isolation(scratch: ScratchDb, world: World) -> None:
    sql = "SELECT count(*) FROM answer WHERE id = :v"
    assert _count(scratch.app_url, world.a.tenant, sql, v=world.a.answer_id) == 1
    assert _count(scratch.app_url, world.a.tenant, sql, v=world.b.answer_id) == 0


def test_citation_read_isolation(scratch: ScratchDb, world: World) -> None:
    sql = "SELECT count(*) FROM citation WHERE answer_id = :v"
    assert _count(scratch.app_url, world.a.tenant, sql, v=world.a.answer_id) == 1
    assert _count(scratch.app_url, world.a.tenant, sql, v=world.b.answer_id) == 0


def test_procedure_progress_read_isolation(scratch: ScratchDb, world: World) -> None:
    sql = "SELECT count(*) FROM procedure_progress WHERE user_id = :v"
    assert _count(scratch.app_url, world.a.tenant, sql, v=world.a.user) == 1
    assert _count(scratch.app_url, world.a.tenant, sql, v=world.b.user) == 0


def test_document_review_audit_read_isolation(scratch: ScratchDb, world: World) -> None:
    sql = "SELECT count(*) FROM document_review_audit WHERE document_id = :v"
    assert _count(scratch.app_url, world.a.tenant, sql, v=world.a.document_id) == 1
    assert _count(scratch.app_url, world.a.tenant, sql, v=world.b.document_id) == 0


# --- write isolation: UPDATE, DELETE and INSERT of a foreign row ------------------------
# Outcome per table follows its grants (migrations b7e2d41c9a30, c4a91e7f2b58,
# b7d2e4f9a613, e5a3c91d7b24, d4c8a1e97f36): "filtered" where the DML is granted and RLS
# matches 0 rows, "denied" where lawbyai_app has no grant for it at all.


def test_tenants_write_isolation(scratch: ScratchDb, world: World) -> None:
    a, b = world.a.tenant, world.b.tenant
    _assert_filtered(scratch.app_url, a, UPDATE_TENANT, v=b)
    _assert_filtered(scratch.app_url, a, DELETE_TENANT, v=b)
    _assert_rls_rejected(scratch.app_url, a, INSERT_TENANT, id=f"tlx-{_hex()}")
    assert _count(scratch.owner_url, b, "SELECT count(*) FROM tenants WHERE id = :v", v=b) == 1


def test_users_write_isolation(scratch: ScratchDb, world: World) -> None:
    a, b = world.a.tenant, world.b.tenant
    _assert_filtered(scratch.app_url, a, UPDATE_USER, v=world.b.user)
    _assert_filtered(scratch.app_url, a, DELETE_USER, v=world.b.user)
    _assert_rls_rejected(
        scratch.app_url, a, INSERT_USER, id=f"ux-{_hex()}", tid=b, email=f"ux-{_hex()}@x.pl"
    )
    sql = "SELECT count(*) FROM users WHERE id = :v"
    assert _count(scratch.owner_url, b, sql, v=world.b.user) == 1


def test_admin_action_audit_write_isolation(scratch: ScratchDb, world: World) -> None:
    a, b = world.a.tenant, world.b.tenant
    _assert_denied(scratch.app_url, a, UPDATE_AUDIT, v=world.b.audit_id)
    _assert_denied(scratch.app_url, a, DELETE_AUDIT, v=world.b.audit_id)
    _assert_rls_rejected(
        scratch.app_url, a, INSERT_AUDIT, tid=b, actor=world.a.user, target=world.a.user
    )
    sql = "SELECT count(*) FROM admin_action_audit WHERE id = :v"
    assert _count(scratch.owner_url, b, sql, v=world.b.audit_id) == 1


def test_failed_tasks_write_isolation(scratch: ScratchDb, world: World) -> None:
    a, b = world.a.tenant, world.b.tenant
    _assert_filtered(scratch.app_url, a, UPDATE_FAILED_TASK, v=world.b.task_id)
    _assert_denied(scratch.app_url, a, DELETE_FAILED_TASK, v=world.b.task_id)
    _assert_rls_rejected(scratch.app_url, a, INSERT_FAILED_TASK, task_id=f"ftx-{_hex()}", tid=b)
    sql = "SELECT count(*) FROM failed_tasks WHERE task_id = :v"
    assert _count(scratch.owner_url, b, sql, v=world.b.task_id) == 1


def test_answer_write_isolation(scratch: ScratchDb, world: World) -> None:
    a, b = world.a.tenant, world.b.tenant
    _assert_denied(scratch.app_url, a, UPDATE_ANSWER, v=world.b.answer_id)
    _assert_filtered(scratch.app_url, a, DELETE_ANSWER, v=world.b.answer_id)
    _assert_rls_rejected(
        scratch.app_url, a, INSERT_ANSWER, id=uuid.uuid4(), tid=b, uid=world.b.user
    )
    sql = "SELECT count(*) FROM answer WHERE id = :v"
    assert _count(scratch.owner_url, b, sql, v=world.b.answer_id) == 1


def test_citation_write_isolation(scratch: ScratchDb, world: World) -> None:
    a, b = world.a.tenant, world.b.tenant
    _assert_denied(scratch.app_url, a, UPDATE_CITATION, v=world.b.answer_id)
    _assert_denied(scratch.app_url, a, DELETE_CITATION, v=world.b.answer_id)
    _assert_rls_rejected(scratch.app_url, a, INSERT_CITATION_2, aid=world.b.answer_id, tid=b)
    sql = "SELECT count(*) FROM citation WHERE answer_id = :v"
    assert _count(scratch.owner_url, b, sql, v=world.b.answer_id) == 1


def test_procedure_progress_write_isolation(scratch: ScratchDb, world: World) -> None:
    a, b = world.a.tenant, world.b.tenant
    _assert_denied(scratch.app_url, a, UPDATE_PROGRESS, v=world.b.user)
    _assert_filtered(scratch.app_url, a, DELETE_PROGRESS, v=world.b.user)
    _assert_rls_rejected(
        scratch.app_url, a, INSERT_PROGRESS, tid=b, uid=world.b.user, step="two", slug=SLUG
    )
    sql = "SELECT count(*) FROM procedure_progress WHERE user_id = :v"
    assert _count(scratch.owner_url, b, sql, v=world.b.user) == 1


def test_document_review_audit_write_isolation(scratch: ScratchDb, world: World) -> None:
    """The app has SELECT only: the review functions write the rows."""
    a, own = world.a.tenant, world.a.document_id
    _assert_denied(scratch.app_url, a, UPDATE_REVIEW, v=own)
    _assert_denied(scratch.app_url, a, DELETE_REVIEW, v=own)
    _assert_denied(scratch.app_url, a, "TRUNCATE document_review_audit")
    _assert_denied(scratch.app_url, a, INSERT_REVIEW, tid=a)


def test_citation_insert_rejects_a_foreign_answer_even_with_own_tenant(
    scratch: ScratchDb, world: World
) -> None:
    """``tenant_id`` = A passes RLS; ``answer_id`` from B fails the composite FK, not RLS."""
    with pytest.raises(DBAPIError, match="foreign key"):
        tenant_sql(
            scratch.app_url,
            world.a.tenant,
            INSERT_CITATION_3,
            aid=world.b.answer_id,
            tid=world.a.tenant,
        )


# --- no tenant set -----------------------------------------------------------------------


@pytest.mark.parametrize("table", RLS_TABLES)
def test_no_tenant_set_shows_zero_rows(scratch: ScratchDb, world: World, table: str) -> None:
    """Scenario: no tenant set (the setting is never set on the connection)."""
    sql = f"SELECT count(*) FROM {table}"  # noqa: S608 -- table is one of RLS_TABLES, not input
    assert _unset_tenant_rows(scratch.app_url, sql) == [(0,)]


@pytest.mark.parametrize("table", RLS_TABLES)
def test_empty_tenant_shows_zero_rows(scratch: ScratchDb, world: World, table: str) -> None:
    """An empty tenant setting is the same as no tenant: zero rows."""
    sql = f"SELECT count(*) FROM {table}"  # noqa: S608 -- table is one of RLS_TABLES, not input
    assert _count(scratch.app_url, "", sql) == 0


# --- shared documents --------------------------------------------------------------------


def test_legal_document_rls_is_enabled_and_not_forced(scratch: ScratchDb) -> None:
    rows = tenant_sql(scratch.app_url, "", RLS_STATE_SQL, names=["legal_document"])
    assert [tuple(row) for row in rows] == [("legal_document", True, False)]


@pytest.fixture
def shared_document(scratch: ScratchDb) -> Iterator[str]:
    doc_id = str(uuid.uuid4())
    tenant_sql(scratch.owner_url, "", INSERT_DOCUMENT, id=doc_id, tid=None)
    yield doc_id
    tenant_sql(scratch.owner_url, "", DELETE_DOCUMENT, v=doc_id)


def test_tenants_and_no_tenant_read_the_shared_document(
    scratch: ScratchDb, world: World, shared_document: str
) -> None:
    for tenant in (world.a.tenant, world.b.tenant, ""):
        assert _count(scratch.app_url, tenant, COUNT_DOCUMENT, v=shared_document) == 1
    assert _unset_tenant_rows(scratch.app_url, COUNT_DOCUMENT, v=shared_document) == [(1,)]


def test_private_document_is_read_by_its_tenant_only(scratch: ScratchDb, world: World) -> None:
    doc_id = world.b.document_id
    assert _count(scratch.app_url, world.b.tenant, COUNT_DOCUMENT, v=doc_id) == 1
    assert _count(scratch.app_url, world.a.tenant, COUNT_DOCUMENT, v=doc_id) == 0
    assert _count(scratch.app_url, "", COUNT_DOCUMENT, v=doc_id) == 0


def test_tenant_writes_neither_foreign_nor_shared_documents(
    scratch: ScratchDb, world: World, shared_document: str
) -> None:
    a, b = world.a.tenant, world.b.tenant
    for doc_id in (world.b.document_id, shared_document):
        _assert_filtered(scratch.app_url, a, UPDATE_DOCUMENT, v=doc_id)
        _assert_filtered(scratch.app_url, a, DELETE_DOCUMENT, v=doc_id)
    for tenant in (b, None):
        _assert_rls_rejected(scratch.app_url, a, INSERT_DOCUMENT, id=str(uuid.uuid4()), tid=tenant)
        _assert_rls_rejected(scratch.app_url, a, MOVE_DOCUMENT, v=world.a.document_id, to=tenant)


def test_no_tenant_writes_shared_documents_only(
    scratch: ScratchDb, world: World, shared_document: str
) -> None:
    assert len(tenant_sql(scratch.app_url, "", UPDATE_DOCUMENT, v=shared_document)) == 1
    _assert_filtered(scratch.app_url, "", UPDATE_DOCUMENT, v=world.a.document_id)
    _assert_filtered(scratch.app_url, "", DELETE_DOCUMENT, v=world.a.document_id)
    _assert_rls_rejected(
        scratch.app_url, "", INSERT_DOCUMENT, id=str(uuid.uuid4()), tid=world.a.tenant
    )


@pytest.fixture
def chunks(scratch: ScratchDb, world: World, shared_document: str) -> World:
    """One chunk for the document of each tenant and one for the shared document."""
    for tenant, document_id in (
        (world.a.tenant, world.a.document_id),
        (world.b.tenant, world.b.document_id),
        ("", shared_document),
    ):
        tenant_sql(scratch.app_url, tenant, DELETE_CHUNK, v=document_id)
        tenant_sql(scratch.app_url, tenant, INSERT_CHUNK, id=document_id, pos=0)
    return world


def test_chunk_read_isolation(scratch: ScratchDb, chunks: World, shared_document: str) -> None:
    """The text of a chunk follows its document, also in a query without a join.

    ``chunk`` has no ``tenant_id``, so the list of tenant tables above does not hold it.
    """
    state = tenant_sql(scratch.app_url, "", RLS_STATE_SQL, names=["chunk"])
    assert [tuple(row) for row in state] == [("chunk", True, True)]
    a, b = chunks.a, chunks.b
    assert _count(scratch.app_url, a.tenant, COUNT_CHUNK, v=a.document_id) == 1
    assert _count(scratch.app_url, a.tenant, COUNT_CHUNK, v=b.document_id) == 0
    assert _count(scratch.app_url, "", COUNT_CHUNK, v=a.document_id) == 0
    assert _unset_tenant_rows(scratch.app_url, COUNT_CHUNK, v=a.document_id)[0][0] == 0
    for tenant in (a.tenant, b.tenant, ""):
        assert _count(scratch.app_url, tenant, COUNT_CHUNK, v=shared_document) == 1


def test_chunk_write_isolation(scratch: ScratchDb, chunks: World, shared_document: str) -> None:
    a = chunks.a.tenant
    for document_id in (chunks.b.document_id, shared_document):
        _assert_filtered(scratch.app_url, a, UPDATE_CHUNK, v=document_id)
        _assert_filtered(scratch.app_url, a, DELETE_CHUNK, v=document_id)
        _assert_rls_rejected(scratch.app_url, a, INSERT_CHUNK, id=document_id, pos=1)
    _assert_filtered(scratch.app_url, "", DELETE_CHUNK, v=chunks.a.document_id)


def test_chunks_go_with_their_document(scratch: ScratchDb, chunks: World) -> None:
    """The cascade removes the chunks, although the policies bind the table owner too."""
    b, document_id = chunks.b.tenant, chunks.b.document_id
    assert _count(scratch.app_url, b, COUNT_CHUNK, v=document_id) == 1
    tenant_sql(scratch.app_url, b, DELETE_DOCUMENT, v=document_id)
    # A chunk without its document is hidden. The same id again would show one that is left.
    tenant_sql(scratch.app_url, b, INSERT_DOCUMENT, id=document_id, tid=b)
    assert _count(scratch.app_url, b, COUNT_CHUNK, v=document_id) == 0


def test_version_isolation(scratch: ScratchDb, world: World, shared_document: str) -> None:
    """A version follows the read and write rule of its document, also without a join."""
    state = tenant_sql(scratch.app_url, "", RLS_STATE_SQL, names=["document_version"])
    assert [tuple(row) for row in state] == [("document_version", True, True)]
    a, b = world.a, world.b
    for tenant, document_id in ((a.tenant, b.document_id), (a.tenant, shared_document)):
        _assert_rls_rejected(scratch.app_url, tenant, INSERT_VERSION, v=document_id)
    for tenant, document_id in (
        (a.tenant, a.document_id),
        (b.tenant, b.document_id),
        ("", shared_document),
    ):
        tenant_sql(scratch.app_url, tenant, INSERT_VERSION, v=document_id)

    def count(tenant: str, document_id: str) -> int:
        return tenant_sql(scratch.app_url, tenant, COUNT_VERSION, v=document_id)[0][0]

    assert [count(a.tenant, d) for d in (a.document_id, b.document_id, shared_document)] == [
        1,
        0,
        1,
    ]
    assert [count("", d) for d in (a.document_id, b.document_id, shared_document)] == [0, 0, 1]

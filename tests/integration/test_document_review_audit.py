"""Review audit, row level security in the store, and the migration (issue #319).

Marked ``integration``. ``test_tenant_leak.py`` proves the policies with plain SQL.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from factories.scratch_db import ScratchDb, scratch_database, tenant_sql
from sqlalchemy.exc import DBAPIError

from core.chunks import DocumentChunk
from core.content_hash import text_digest
from core.security import ADMIN, RequestPrincipal, principal_context, tenant_context
from plugins.relational_db import postgres
from plugins.relational_db.chunks import ChunkDocumentMissingError
from plugins.relational_db.postgres import PostgreSQLStore, StoreDocumentNotFoundError

pytestmark = [pytest.mark.integration, pytest.mark.security]

REPO_ROOT = Path(__file__).resolve().parents[2]
BEFORE, REVISION = "a2c5e81f7d36", "c9d4b72e15a8"
BEFORE_READ_TEXT, READ_TEXT_REVISION = "f28b6d0e1a42", "a9c3e7d15f62"
ACTOR = "admin@example.com"
CONTENT = "podatek"
MARKER = text_digest(CONTENT)
AUDIT = "SELECT action, actor, tenant_id FROM document_review_audit WHERE document_id = :i"
FUNCTIONS_SQL = """
    SELECT p.proname, pg_get_userbyid(p.proowner), p.prosecdef,
           has_function_privilege('lawbyai_app', p.oid, 'EXECUTE'),
           EXISTS (SELECT 1 FROM aclexplode(p.proacl) WHERE grantee = 0)
    FROM pg_proc p
    WHERE p.proname IN ('approve_document', 'reject_document', 'search_document_ids')
    ORDER BY 1
"""

Save = Callable[..., str]


@pytest.fixture
def store(postgres_url: str) -> Iterator[PostgreSQLStore]:
    plugin = PostgreSQLStore()
    plugin.initialize()
    yield plugin
    plugin.close()


@pytest.fixture
def tenant() -> str:
    return f"review-{uuid.uuid4().hex}"


@pytest.fixture
def save(store: PostgreSQLStore, owner_sql: Callable[..., list[Any]]) -> Iterator[Save]:
    ids: list[str] = []

    def run(tenant: str | None, **extra: Any) -> str:
        doc_id = f"review-{uuid.uuid4().hex}"
        ids.append(doc_id)
        payload = {
            "id": doc_id,
            "title": "Dokument",
            "content": CONTENT,
            "source": "test",
            "source_url": f"https://example.invalid/{doc_id}",
            **extra,
        }
        return store.save_document(payload, tenant_id=tenant)

    yield run
    owner_sql("x", "DELETE FROM legal_document WHERE id = ANY(:ids)", ids=ids)
    owner_sql("x", "DELETE FROM rejected_document WHERE document_id = ANY(:ids)", ids=ids)


def _audit(url: str, tenant: str | None, doc_id: str) -> list[tuple[Any, ...]]:
    return [tuple(row) for row in tenant_sql(url, tenant or "", AUDIT + " ORDER BY id", i=doc_id)]


@pytest.mark.parametrize("shared", [True, False], ids=["shared", "private"])
def test_approve_writes_one_row_and_a_second_approve_none(
    store: PostgreSQLStore, save: Save, postgres_url: str, tenant: str, shared: bool
) -> None:
    owner = None if shared else tenant
    doc_id = save(owner)

    with principal_context(RequestPrincipal(ACTOR, ADMIN)), tenant_context("another-tenant"):
        store.approve(doc_id, expected_hash=MARKER)
        store.approve(doc_id, expected_hash=MARKER)

    assert _audit(postgres_url, owner, doc_id) == [("approve", ACTOR, owner)]


def test_reject_of_another_tenants_document_writes_both_audit_rows(
    store: PostgreSQLStore, save: Save, postgres_url: str, tenant: str
) -> None:
    doc_id = save(tenant)

    with principal_context(RequestPrincipal(ACTOR, ADMIN)), tenant_context("another-tenant"):
        store.reject(doc_id)

    assert store.get_document(doc_id, tenant_id=tenant) is None
    assert _audit(postgres_url, tenant, doc_id) == [("reject", ACTOR, tenant)]
    assert store.is_rejected(f"https://example.invalid/{doc_id}")


@pytest.mark.parametrize(
    ("action", "args"), [("approve", {"expected_hash": MARKER}), ("reject", {})]
)
def test_unknown_document_writes_no_audit_row(
    store: PostgreSQLStore, postgres_url: str, action: str, args: dict[str, str]
) -> None:
    doc_id = f"missing-{uuid.uuid4().hex}"
    with (
        principal_context(RequestPrincipal(ACTOR, ADMIN)),
        pytest.raises(StoreDocumentNotFoundError),
    ):
        getattr(store, action)(doc_id, **args)
    assert _audit(postgres_url, None, doc_id) == []


def test_failed_reject_rolls_back_the_audit_row(
    store: PostgreSQLStore,
    save: Save,
    postgres_url: str,
    tenant: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    doc_id = save(tenant)

    def fail(*_: object) -> None:
        raise RuntimeError("lock failed")

    monkeypatch.setattr(postgres, "_lock_url", fail)
    with (
        principal_context(RequestPrincipal(ACTOR, ADMIN)),
        pytest.raises(RuntimeError, match="lock failed"),
    ):
        store.reject(doc_id)

    assert store.get_document(doc_id, tenant_id=tenant) is not None
    assert _audit(postgres_url, tenant, doc_id) == []


def test_store_sets_the_resolved_tenant_not_the_context_tenant(
    store: PostgreSQLStore, save: Save, tenant: str
) -> None:
    """The fetch task passes the tenant as an argument and has no context tenant."""
    with tenant_context("another-tenant"):
        doc_id = save(tenant)
        store.update_document(doc_id, {"title": "Nowy"}, tenant_id=tenant)
        document = store.get_document(doc_id, tenant_id=tenant)
        hits = store.search_documents("podatki", limit=1000, tenant_id=tenant)
        assert document is not None
        assert document["title"] == "Nowy"
        assert doc_id in [hit["id"] for hit in hits]
        assert store.get_document(doc_id) is None
        store.delete_document(doc_id, tenant_id=tenant)
    assert store.get_document(doc_id, tenant_id=tenant) is None


def test_saving_a_hidden_id_is_not_found(store: PostgreSQLStore, save: Save, tenant: str) -> None:
    doc_id = save(tenant)
    with pytest.raises(StoreDocumentNotFoundError):
        save("another-tenant", id=doc_id)
    document = store.get_document(doc_id, tenant_id=tenant)
    assert document is not None
    assert document["tenant_id"] == tenant


def test_function_search_reads_only_what_the_tenant_can_read(
    save: Save, postgres_url: str, tenant: str
) -> None:
    own, foreign, shared = save(tenant), save(f"{tenant}-other"), save(None)
    sql = "SELECT public.search_document_ids(plainto_tsquery('simple', 'podatek'))"
    ours = {own, foreign, shared}
    assert {row[0] for row in tenant_sql(postgres_url, tenant, sql)} & ours == {own, shared}
    assert {row[0] for row in tenant_sql(postgres_url, "", sql)} & ours == {shared}


def test_functions_belong_to_the_auth_role_and_only_the_app_runs_them(owner_url: str) -> None:
    rows = [tuple(row) for row in tenant_sql(owner_url, "", FUNCTIONS_SQL)]
    names = ("approve_document", "reject_document", "search_document_ids")
    assert rows == [(name, "lawbyai_auth", True, True, False) for name in names]


# --- migration ----------------------------------------------------------------------


@pytest.fixture
def scratch() -> Iterator[ScratchDb]:
    with scratch_database("review") as db:
        yield db


def _config(url: str) -> Config:
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(REPO_ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    return cfg


def test_migration_up_down_and_up(scratch: ScratchDb) -> None:
    cfg = _config(scratch.owner_url)
    for _ in range(2):
        command.upgrade(cfg, REVISION)
        command.downgrade(cfg, BEFORE)
        assert tenant_sql(scratch.owner_url, "", FUNCTIONS_SQL) == []
        leftovers = (
            "SELECT count(*) FROM pg_policies WHERE tablename = 'legal_document' "
            "UNION ALL SELECT count(*) FROM pg_class WHERE relname = 'document_review_audit'"
        )
        assert [row[0] for row in tenant_sql(scratch.owner_url, "", leftovers)] == [0, 0]


def test_approve_text_migration_up_down_and_up(scratch: ScratchDb) -> None:
    """One function each time: an old one that stays would approve without a marker."""
    cfg = _config(scratch.owner_url)
    signature = (
        "SELECT pg_get_function_identity_arguments(oid) FROM pg_proc "
        "WHERE proname = 'approve_document'"
    )
    old = "p_id text, p_area text, p_actor text"
    names = ("approve_document", "reject_document", "search_document_ids")
    for _ in range(2):
        for move, revision, args in (
            (command.upgrade, READ_TEXT_REVISION, f"{old}, p_hash text"),
            (command.downgrade, BEFORE_READ_TEXT, old),
        ):
            move(cfg, revision)
            assert [row[0] for row in tenant_sql(scratch.owner_url, "", signature)] == [args]
            rows = [tuple(row) for row in tenant_sql(scratch.owner_url, "", FUNCTIONS_SQL)]
            assert rows == [(name, "lawbyai_auth", True, True, False) for name in names]
            path = "SELECT proconfig FROM pg_proc WHERE proname = 'approve_document'"
            [(config,)] = tenant_sql(scratch.owner_url, "", path)
            assert config == ["search_path=pg_catalog, pg_temp"]
    command.downgrade(cfg, BEFORE)
    assert tenant_sql(scratch.owner_url, "", FUNCTIONS_SQL) == []


def test_downgrade_stops_while_audit_rows_exist(scratch: ScratchDb) -> None:
    cfg = _config(scratch.owner_url)
    command.upgrade(cfg, REVISION)
    insert = (
        "INSERT INTO legal_document (id, title, content, source, source_url, last_updated, "
        "is_processed, tenant_id) VALUES ('d', 't', 'c', 's', 'u', now(), false, 'ten')"
    )
    tenant_sql(scratch.owner_url, "", insert)
    approve = "SELECT public.approve_document('d', 'taxes', 'a@x.pl')"
    assert tenant_sql(scratch.app_url, "", approve)[0][0] == "approved"

    with pytest.raises(RuntimeError, match="document_review_audit holds 1 rows"):
        command.downgrade(cfg, BEFORE)

    assert _audit(scratch.app_url, "ten", "d") == [("approve", "a@x.pl", "ten")]
    with pytest.raises(DBAPIError, match="ck_legal_document_area"):
        tenant_sql(
            scratch.app_url,
            "ten",
            "UPDATE legal_document SET area = 'tax' WHERE id = 'd'",
        )


def test_chunks_of_a_tenant_document_need_its_tenant(
    store: PostgreSQLStore, save: Save, tenant: str
) -> None:
    doc_id = save(tenant)
    chunks = [DocumentChunk(doc_id, 0, 0, 6, "dzieci", "https://example.invalid/a")]
    with pytest.raises(ChunkDocumentMissingError):
        store.chunk_store().replace(doc_id, chunks)
    with tenant_context(tenant):
        store.chunk_store().replace(doc_id, chunks)
        assert store.chunk_store().list_for_document(doc_id) == chunks
    assert store.chunk_store().list_for_document(doc_id) == []
    store.delete_document(doc_id, tenant_id=tenant)
    with tenant_context(tenant):
        assert store.chunk_store().list_for_document(doc_id) == []

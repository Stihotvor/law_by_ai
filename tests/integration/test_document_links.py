"""Integration tests: ``document_link`` rows of approved laws, as ``lawbyai_app``."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from factories.db_probe import can_connect
from factories.scratch_db import scratch_database
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import ProgrammingError

from agents.knowledge_graph import extract_links
from config.settings import get_settings
from core.content_hash import text_digest
from core.security import ADMIN, RequestPrincipal, principal_context, tenant_context
from plugins.relational_db.document_links import PostgresDocumentLinkStore
from plugins.relational_db.postgres import PostgreSQLStore, apply_tenant_rls

pytestmark = pytest.mark.integration

ROOT = Path(__file__).resolve().parents[2]
# No other test uses this key: the database is shared.
KEY = "DU/2024/38800"
TEXT = (ROOT / "tests" / "fixtures" / "laws" / "DU_2024_400.txt").read_text(encoding="utf-8")


@pytest.fixture
def documents(postgres_url: str) -> Iterator[PostgreSQLStore]:
    store = PostgreSQLStore()
    store.initialize()
    yield store
    store.close()


@pytest.fixture
def links(postgres_url: str) -> Iterator[PostgresDocumentLinkStore]:
    engine = create_engine(postgres_url)
    apply_tenant_rls(engine)
    yield PostgresDocumentLinkStore(engine)
    engine.dispose()


def _save(
    store: PostgreSQLStore,
    *,
    eli: str | None = KEY,
    tenant: str | None = None,
    approve: bool = True,
) -> str:
    document_id = store.save_document(
        {
            "title": "Ustawa",
            "content": TEXT,
            "source": "sejm_eli",
            "source_url": f"https://example.invalid/links/{uuid.uuid4().hex}",
            "metadata": {"eli": eli} if eli else {},
            "last_updated": datetime.now(UTC),
        },
        tenant,
    )
    if approve:
        with principal_context(RequestPrincipal("admin@example.com", ADMIN)):
            store.approve(document_id, expected_hash=text_digest(TEXT))
    return document_id


def test_links_are_replaced_and_go_with_the_document(
    documents: PostgreSQLStore, links: PostgresDocumentLinkStore
) -> None:
    document_id = _save(documents)
    law = links.read_law(document_id)
    assert law is not None
    rows = extract_links(law.law_key, law.content).rows()
    for _ in range(2):
        assert links.replace_links(law, rows)
        assert links.links_of(document_id) == rows
    assert links.replace_links(law, rows[:1])
    assert links.links_of(document_id) == rows[:1]

    documents.delete_document(document_id)
    assert links.links_of(document_id) == []
    assert not links.replace_links(law, rows)
    assert links.links_of(document_id) == []


def test_only_approved_documents_with_an_eli_id_are_laws(
    documents: PostgreSQLStore, links: PostgresDocumentLinkStore
) -> None:
    shared, own = _save(documents), _save(documents, tenant="A")
    others = [
        _save(documents, approve=False),
        _save(documents, eli=None),
        _save(documents, eli="not an id"),
    ]
    newer = _save(documents, tenant="A")
    assert {shared, newer} <= set(links.current_law_ids())
    assert own not in links.current_law_ids()
    documents.delete_document(newer, "A")
    found = links.current_law_ids()
    assert {shared, own} <= set(found)
    assert not set(others) & set(found)
    assert [links.read_law(doc) for doc in [*others, "missing"]] == [None] * 4
    law = links.read_law(own)
    assert law is not None
    assert (law.tenant_id, law.law_key, law.content) == ("A", KEY, TEXT)
    for document_id in (shared, *others):
        documents.delete_document(document_id)
    documents.delete_document(own, "A")


def test_job_reaches_all_tenants_and_a_tenant_sees_its_own_and_shared_links(
    documents: PostgreSQLStore, links: PostgresDocumentLinkStore, postgres_url: str
) -> None:
    ids = {tenant: _save(documents, tenant=tenant) for tenant in (None, "A", "B")}
    assert set(ids.values()) <= set(links.current_law_ids())
    laws = {tenant: links.read_law(document_id) for tenant, document_id in ids.items()}
    for tenant, law in laws.items():
        assert law is not None
        assert law.tenant_id == tenant
        assert links.replace_links(law, extract_links(KEY, law.content).rows())

    def visible() -> set[str | None]:
        return {tenant for tenant, document_id in ids.items() if links.links_of(document_id)}

    assert visible() == {None}
    for tenant in ("A", "B"):
        with tenant_context(tenant):
            assert visible() == {None, tenant}
    # A tenant cannot write the links of another tenant or of a shared document.
    engine = create_engine(postgres_url)
    apply_tenant_rls(engine)
    remove = text("DELETE FROM document_link WHERE document_id = ANY(:ids)")
    add = text(
        "INSERT INTO document_link (document_id, position, source_key, relationship, reason, "
        "quote) VALUES (:id, 99999, 'DU/2024/1', 'CITES', 'no_year', 'q')"
    )
    foreign = [ids[None], ids["B"]]
    with tenant_context("A"):
        with engine.begin() as conn:
            assert conn.execute(remove, {"ids": foreign}).rowcount == 0
        for document_id in foreign:
            with (
                engine.connect() as conn,
                pytest.raises(ProgrammingError, match="row-level security"),
            ):
                conn.execute(add, {"id": document_id})
    engine.dispose()
    for tenant, document_id in ids.items():
        documents.delete_document(document_id, tenant)


def test_app_role_cannot_change_a_link(postgres_url: str) -> None:
    engine = create_engine(postgres_url)
    try:
        with engine.connect() as conn, pytest.raises(ProgrammingError, match="permission denied"):
            conn.execute(text("UPDATE document_link SET quote = ''"))
    finally:
        engine.dispose()


def test_migration_goes_down_and_up() -> None:
    if not can_connect(get_settings().postgres_url):
        pytest.skip("PostgreSQL unavailable")
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    with scratch_database("mig388") as db, pytest.MonkeyPatch.context() as mp:
        mp.setenv("POSTGRES_URL", db.app_url)
        mp.setenv("POSTGRES_OWNER_URL", db.owner_url)
        engine = create_engine(db.owner_url)
        try:
            for revision, exists in (("c1d7a4e93b60", True), ("c1d7a4e93b60-1", False)):
                if exists:
                    command.upgrade(cfg, revision)
                else:
                    command.downgrade(cfg, revision)
                assert inspect(engine).has_table("document_link") is exists
            command.upgrade(cfg, "head")
            assert inspect(engine).has_table("document_link")
        finally:
            engine.dispose()

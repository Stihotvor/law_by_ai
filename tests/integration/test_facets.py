"""Facet columns, search filters and facet counts (issue #104).

Marked ``integration``. The store tests use unique words, types and tenants, because
other tests share the table. The migration tests use a scratch database.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from factories.scratch_db import ScratchDb, scratch_database
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError

from core.content_hash import text_digest
from core.documents import DocumentFilters, FacetCount
from core.security import ADMIN, RequestPrincipal, principal_context
from plugins.relational_db.postgres import PostgreSQLStore

pytestmark = pytest.mark.integration

REPO_ROOT = Path(__file__).resolve().parents[2]
BEFORE, COLUMNS_REVISION, INDEX_REVISION = "d1c7a5e09b34", "d4f1a7c2e8b5", "e7b39c60d1f4"
INDEX = "ix_legal_document_tenant_status_updated"
COLUMNS = {"doc_type", "jurisdiction", "area"}

Save = Callable[..., str]


@pytest.fixture
def store(postgres_url: str) -> Iterator[PostgreSQLStore]:
    plugin = PostgreSQLStore()
    plugin.initialize()
    yield plugin
    plugin.close()


@pytest.fixture
def tenant() -> str:
    return f"facet-{uuid.uuid4().hex}"


@pytest.fixture
def word() -> str:
    """A word of letters that no other row holds."""
    return "zq" + uuid.uuid4().hex.translate(str.maketrans("0123456789abcdef", "bcdfghjklmnprstw"))


@pytest.fixture
def save(store: PostgreSQLStore, owner_sql: Callable[..., list[Any]]) -> Iterator[Save]:
    """Save a document, approve it when *area* is given, and delete it after the test."""
    ids: list[str] = []

    def run(content: str, *, tenant: str | None, area: str | None = None, **extra: Any) -> str:
        doc_id = f"facet-{uuid.uuid4().hex}"
        ids.append(doc_id)
        payload = {
            "id": doc_id,
            "title": "Dokument",
            "content": content,
            "source": "test",
            "source_url": f"https://example.invalid/{doc_id}",
            **extra,
        }
        store.save_document(payload, tenant_id=tenant)
        if area is not None:
            with principal_context(RequestPrincipal("admin@example.com", ADMIN)):
                store.approve(doc_id, area, expected_hash=text_digest(content))
        return doc_id

    yield run
    owner_sql("x", "DELETE FROM legal_document WHERE id = ANY(:ids)", ids=ids)


def _found(store: PostgreSQLStore, word: str, tenant: str | None, **filters: Any) -> set[str]:
    hits = store.search_documents(
        word, limit=100, tenant_id=tenant, filters=DocumentFilters(**filters)
    )
    return {hit["id"] for hit in hits}


def test_counts_match_rows(store: PostgreSQLStore, save: Save, tenant: str, word: str) -> None:
    for number in range(10):
        area = "family" if number < 6 else "taxes"
        save(word, tenant=tenant, area=area, doc_type="act" if number < 3 else "decree")
    save(word, tenant=tenant)

    assert store.facet_counts(word, tenant_id=tenant) == [
        FacetCount("area", "family", 6),
        FacetCount("area", "taxes", 4),
        FacetCount("doc_type", "decree", 7),
        FacetCount("doc_type", "act", 3),
    ]


def test_filters_are_joined_with_and(
    store: PostgreSQLStore, save: Save, tenant: str, word: str
) -> None:
    both = save(word, tenant=tenant, area="family", doc_type="act", jurisdiction="PL")
    save(word, tenant=tenant, area="family", doc_type="decree", jurisdiction="PL")
    save(word, tenant=tenant, area="taxes", doc_type="act", jurisdiction="PL")

    assert _found(store, word, tenant, area="family", doc_type="act") == {both}
    assert store.facet_counts(
        word, tenant_id=tenant, filters=DocumentFilters(area="family", doc_type="act")
    ) == [
        FacetCount("area", "family", 1),
        FacetCount("jurisdiction", "PL", 1),
        FacetCount("doc_type", "act", 1),
    ]


def test_filter_applies_before_the_limit(
    store: PostgreSQLStore, save: Save, tenant: str, word: str
) -> None:
    wanted = save(word, tenant=tenant, doc_type="act", last_updated="2024-01-01T00:00:00+00:00")
    save(word, tenant=tenant, doc_type="decree", last_updated="2025-01-01T00:00:00+00:00")

    hits = store.search_documents(
        word, limit=1, tenant_id=tenant, filters=DocumentFilters(doc_type="act")
    )

    assert [hit["id"] for hit in hits] == [wanted]


def test_status_and_date_filters(
    store: PostgreSQLStore, save: Save, tenant: str, word: str
) -> None:
    old = save(word, tenant=tenant, last_updated="2024-01-01T00:00:00+00:00")
    new = save(word, tenant=tenant, area="taxes", last_updated="2025-01-01T00:00:00+00:00")
    start_of_2025 = datetime(2025, 1, 1, tzinfo=UTC)

    assert _found(store, word, tenant, status="approved") == {new}
    assert _found(store, word, tenant, updated_from=start_of_2025) == {new}
    assert _found(store, word, tenant, updated_before=start_of_2025) == {old}


def test_counts_never_include_another_tenant(
    store: PostgreSQLStore, save: Save, tenant: str, word: str
) -> None:
    other = f"{tenant}-other"
    save(word, tenant=tenant, doc_type="act")
    save(word, tenant=other, doc_type="secret", jurisdiction="EU")
    save(word, tenant=None, doc_type="act")

    assert store.facet_counts(word, tenant_id=tenant) == [FacetCount("doc_type", "act", 2)]
    assert store.facet_counts(word, tenant_id=None) == [FacetCount("doc_type", "act", 1)]
    blank_query = store.facet_counts(tenant_id=tenant, filters=DocumentFilters(doc_type="secret"))
    assert blank_query == []


def test_no_match_is_an_empty_list(store: PostgreSQLStore, tenant: str, word: str) -> None:
    filters = DocumentFilters(area="taxes")
    assert store.facet_counts(word, tenant_id=tenant, filters=filters) == []
    assert store.search_documents(word, tenant_id=tenant, filters=filters) == []


def test_second_approve_keeps_the_area(
    store: PostgreSQLStore, save: Save, tenant: str, word: str
) -> None:
    doc_id = save(word, tenant=tenant, area="family")

    with principal_context(RequestPrincipal("admin@example.com", ADMIN)):
        store.approve(doc_id, "taxes", expected_hash=text_digest(word))

    document = store.get_document(doc_id, tenant_id=tenant)
    assert document is not None
    assert document["area"] == "family"


# --- migrations ---------------------------------------------------------------------


@pytest.fixture
def scratch() -> Iterator[ScratchDb]:
    with scratch_database("facets") as db:
        yield db


def _config(url: str) -> Config:
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(REPO_ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    return cfg


def _schema(url: str) -> tuple[set[str], bool, str]:
    """Return the facet columns, whether the index is valid, and the revision."""
    engine = create_engine(url, future=True)
    try:
        columns = {c["name"] for c in inspect(engine).get_columns("legal_document")}
        with engine.connect() as conn:
            valid = conn.execute(
                text("SELECT indisvalid FROM pg_index WHERE indexrelid = to_regclass(:i)"),
                {"i": INDEX},
            ).scalar()
            revision = conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
    finally:
        engine.dispose()
    return columns & COLUMNS, bool(valid), revision


def test_migrations_up_down_and_up(scratch: ScratchDb) -> None:
    cfg = _config(scratch.owner_url)
    for _ in range(2):
        command.upgrade(cfg, INDEX_REVISION)
        assert _schema(scratch.owner_url) == (COLUMNS, True, INDEX_REVISION)
        command.downgrade(cfg, COLUMNS_REVISION)
        assert _schema(scratch.owner_url) == (COLUMNS, False, COLUMNS_REVISION)
        command.downgrade(cfg, BEFORE)
        assert _schema(scratch.owner_url) == (set(), False, BEFORE)


def test_index_upgrade_replaces_a_leftover_index(scratch: ScratchDb) -> None:
    """A failed concurrent build leaves an index with the same name."""
    cfg = _config(scratch.owner_url)
    command.upgrade(cfg, COLUMNS_REVISION)
    engine = create_engine(scratch.owner_url, future=True)
    try:
        with engine.begin() as conn:
            conn.execute(text(f"CREATE INDEX {INDEX} ON legal_document (id)"))
        command.upgrade(cfg, INDEX_REVISION)
        with engine.connect() as conn:
            definition = conn.execute(
                text("SELECT indexdef FROM pg_indexes WHERE indexname = :i"), {"i": INDEX}
            ).scalar_one()
    finally:
        engine.dispose()
    assert "(tenant_id, status, last_updated DESC, id DESC)" in definition


def test_area_check_refuses_an_unknown_area(
    save: Save, owner_sql: Callable[..., list[Any]], tenant: str, word: str
) -> None:
    doc_id = save(word, tenant=tenant)
    with pytest.raises(IntegrityError, match="ck_legal_document_area"):
        owner_sql(tenant, "UPDATE legal_document SET area = 'tax' WHERE id = :i", i=doc_id)

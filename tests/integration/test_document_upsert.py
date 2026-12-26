"""``PostgreSQLStore.upsert_document_by_source_url``: one row per tenant and URL.

Marked ``integration``: needs a live PostgreSQL. Skipped if it is unreachable.
"""

from __future__ import annotations

import random
import re
import uuid
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from factories.scratch_db import scratch_database
from sqlalchemy import Select, create_engine, false, text

from core.content_hash import text_digest
from core.documents import SavedDocument, SaveOutcome
from core.security import ADMIN, RequestPrincipal, principal_context, tenant_context
from plugins.relational_db import postgres
from plugins.relational_db.postgres import (
    MAX_SOURCE_URL_CHARS,
    PostgreSQLStore,
    StoreDocumentDuplicateError,
    StoreDocumentRejectedError,
    _owned_row_by_url,
    _unchanged_id_stmt,
    apply_tenant_rls,
)

pytestmark = pytest.mark.integration

OLD = "2026-01-01T00:00:00+00:00"
NEW = "2026-02-01T00:00:00+00:00"
OwnerSql = Callable[..., list[Any]]
REPO_ROOT = Path(__file__).resolve().parents[2]
MANY_ROWS = text(
    "INSERT INTO legal_document (id, title, content, source, source_url, source_url_norm, "
    "last_updated, is_processed, tenant_id) "
    "SELECT gen_random_uuid()::text, 't', 'c', 's', u, u, now(), false, :tenant "
    "FROM (SELECT 'https://example.invalid/' || n AS u FROM generate_series(1, 2000) n) urls"
)


@pytest.fixture
def store(postgres_url: str) -> Iterator[PostgreSQLStore]:
    plugin = PostgreSQLStore()
    plugin.initialize()
    yield plugin
    plugin.close()


@pytest.fixture
def url(owner_sql: OwnerSql) -> Iterator[str]:
    """Unique URL; every row and audit row under it is deleted afterwards."""
    value = f"https://example.invalid/upsert/{uuid.uuid4().hex}"
    yield value
    for table in ("legal_document", "rejected_document"):
        owner_sql("", f"DELETE FROM {table} WHERE starts_with(source_url, :u)", u=value)  # noqa: S608


@pytest.fixture
def rows(owner_sql: OwnerSql, url: str) -> Callable[[], list[Any]]:
    """Return every row under the URL, over all tenants."""
    return lambda: owner_sql(
        "",
        "SELECT id, tenant_id, content FROM legal_document "
        "WHERE starts_with(source_url, :u) ORDER BY tenant_id NULLS FIRST",
        u=url,
    )


def _doc(url: str, **extra: Any) -> dict[str, Any]:
    return {
        "title": "T",
        "content": "C",
        "source": "test",
        "source_url": url,
        "last_updated": OLD,
        **extra,
    }


def _long(url: str, separator: str = "/") -> str:
    """*url* filled to the limit with random CJK letters: 3 bytes each, hard to compress."""
    letters = random.Random(url)  # noqa: S311
    start = url + separator
    return start + "".join(
        chr(letters.randint(0x4E00, 0x9FFF)) for _ in range(MAX_SOURCE_URL_CHARS - len(start))
    )


def _approve(store: PostgreSQLStore, doc_id: str) -> None:
    with principal_context(RequestPrincipal("admin@example.com", ADMIN)):
        store.approve(doc_id, expected_hash=text_digest(_read(store, doc_id)["content"]))


def _read(store: PostgreSQLStore, doc_id: str, tenant: str | None = None) -> dict[str, Any]:
    document = store.get_document(doc_id, tenant)
    assert document is not None
    return document


@pytest.mark.parametrize("variant", ["", "/", "?utm_source=mail", "#art-1"])
def test_second_save_of_one_url_updates_the_row(
    store: PostgreSQLStore, url: str, rows: Callable[[], list[Any]], variant: str
) -> None:
    first = store.upsert_document_by_source_url(_doc(url))
    second = store.upsert_document_by_source_url(
        _doc(url + variant, title="T2", content="dzieci", last_updated=NEW)
    )

    assert (first.outcome, second.outcome) == (SaveOutcome.NEW, SaveOutcome.UPDATED)
    assert second.document_id == first.document_id
    assert len(rows()) == 1
    stored = _read(store, first.document_id)
    assert (stored["title"], stored["content"]) == ("T2", "dzieci")
    assert stored["last_updated"] == NEW
    assert stored["source_url"] == url + variant
    assert first.document_id in {d["id"] for d in store.search_documents("dziecko", limit=500)}


def test_changed_text_needs_a_new_review(store: PostgreSQLStore, url: str) -> None:
    doc_id = store.upsert_document_by_source_url(_doc(url)).document_id
    _approve(store, doc_id)

    store.upsert_document_by_source_url(_doc(url, last_updated=NEW))
    assert _read(store, doc_id)["status"] == "approved"

    store.upsert_document_by_source_url(_doc(url, content="C2"))
    assert _read(store, doc_id)["status"] == "needs_review"


def test_same_text_writes_nothing(
    store: PostgreSQLStore, url: str, owner_sql: OwnerSql, monkeypatch: pytest.MonkeyPatch
) -> None:
    doc_id = store.upsert_document_by_source_url(_doc(url, content="Art. 1.\nTreść")).document_id
    version = "SELECT xmin::text FROM legal_document WHERE id = :id"
    before = owner_sql("", version, id=doc_id)
    monkeypatch.setattr(postgres, "terms_of", lambda *_: pytest.fail("the text was analysed"))

    again = store.upsert_document_by_source_url(
        _doc(url + "/", title="T2", content="Art. 1. Treść ", last_updated=NEW)
    )

    assert again == SavedDocument(doc_id, SaveOutcome.UNCHANGED)
    assert owner_sql("", version, id=doc_id) == before
    assert _read(store, doc_id)["last_updated"] == OLD


def test_same_text_of_another_tenant_is_a_new_document(store: PostgreSQLStore, url: str) -> None:
    store.upsert_document_by_source_url(_doc(url))

    assert store.upsert_document_by_source_url(_doc(url), "up-a").outcome is SaveOutcome.NEW


def test_a_row_with_no_hash_counts_as_changed(
    store: PostgreSQLStore, url: str, owner_sql: OwnerSql
) -> None:
    doc_id = store.upsert_document_by_source_url(_doc(url)).document_id
    owner_sql("", "UPDATE legal_document SET content_hash = NULL WHERE id = :id", id=doc_id)

    outcomes = [store.upsert_document_by_source_url(_doc(url)).outcome for _ in range(2)]

    assert outcomes == [SaveOutcome.UPDATED, SaveOutcome.UNCHANGED]


def test_payload_id_status_and_tenant_are_not_used(store: PostgreSQLStore, url: str) -> None:
    payload = _doc(url, id="chosen", status="approved", tenant_id="other")

    doc_id = store.upsert_document_by_source_url(payload, "up-a").document_id
    again = store.upsert_document_by_source_url(payload, "up-a")

    assert doc_id != "chosen"
    assert again.document_id == doc_id
    stored = _read(store, doc_id, "up-a")
    assert (stored["status"], stored["tenant_id"]) == ("needs_review", "up-a")


def test_each_tenant_has_its_own_row(
    store: PostgreSQLStore, url: str, rows: Callable[[], list[Any]]
) -> None:
    """The strict tenant rule: a save never changes a shared or a foreign row."""
    owners = (None, "up-a", "up-b")
    ids = [
        store.upsert_document_by_source_url(_doc(url, content=str(t)), t).document_id
        for t in owners
    ]
    store.upsert_document_by_source_url(_doc(url, content="changed"), "up-a")

    assert [tuple(r) for r in rows()] == [
        (ids[0], None, "None"),
        (ids[1], "up-a", "changed"),
        (ids[2], "up-b", "up-b"),
    ]


def test_rejected_url_writes_nothing(
    store: PostgreSQLStore, url: str, rows: Callable[[], list[Any]]
) -> None:
    doc_id = store.upsert_document_by_source_url(_doc(url)).document_id
    with principal_context(RequestPrincipal("admin@example.com", ADMIN)):
        store.reject(doc_id)

    with pytest.raises(StoreDocumentRejectedError):
        store.upsert_document_by_source_url(_doc(url + "/"))

    assert rows() == []


@pytest.mark.parametrize("empty", ["", "  "])
def test_empty_url_is_refused(store: PostgreSQLStore, empty: str) -> None:
    with pytest.raises(ValueError, match="source_url"):
        store.upsert_document_by_source_url(_doc(empty))


def test_save_and_update_refuse_the_url_of_another_row(
    store: PostgreSQLStore, url: str, rows: Callable[[], list[Any]]
) -> None:
    store.save_document(_doc(url))
    other = store.save_document(_doc(url + "/other"))
    duplicate = _doc(url + "/")

    with pytest.raises(StoreDocumentDuplicateError) as saved:
        store.save_document(duplicate)
    with pytest.raises(StoreDocumentDuplicateError) as updated:
        store.update_document(other, {"source_url": url})

    assert "id" not in duplicate
    assert len(rows()) == 2
    for caught in (saved, updated):
        assert url not in str(caught.value)
        assert caught.value.__suppress_context__


def test_concurrent_saves_of_one_url_make_one_row(
    store: PostgreSQLStore, url: str, rows: Callable[[], list[Any]]
) -> None:
    with ThreadPoolExecutor(max_workers=5) as pool:
        results = list(
            pool.map(
                lambda n: store.upsert_document_by_source_url(_doc(url, content=f"v{n}")),
                range(20),
            )
        )

    assert len(rows()) == 1
    assert len({r.document_id for r in results}) == 1
    assert [r.outcome for r in results].count(SaveOutcome.NEW) == 1


def test_long_non_latin_url_has_one_row_per_tenant(
    store: PostgreSQLStore, url: str, rows: Callable[[], list[Any]]
) -> None:
    long_url = _long(url)

    outcomes = [
        store.upsert_document_by_source_url(_doc(long_url, content=content), tenant).outcome
        for tenant in (None, "up-a")
        for content in ("C", "C", "C2")
    ]

    assert outcomes == [SaveOutcome.NEW, SaveOutcome.UNCHANGED, SaveOutcome.UPDATED] * 2
    assert [row.tenant_id for row in rows()] == [None, "up-a"]
    with pytest.raises(StoreDocumentDuplicateError):
        store.save_document(_doc(long_url), "up-a")


@pytest.mark.parametrize("separator", ["/", "#"])
def test_long_non_latin_url_can_be_rejected(
    store: PostgreSQLStore, url: str, rows: Callable[[], list[Any]], separator: str
) -> None:
    """With ``#`` only the raw URL is long: the fragment is not in the normalized URL."""
    long_url = _long(url, separator)
    doc_id = store.save_document(_doc(long_url))

    with principal_context(RequestPrincipal("admin@example.com", ADMIN)):
        store.reject(doc_id)

    assert store.is_rejected(long_url)
    assert rows() == []
    with pytest.raises(StoreDocumentRejectedError):
        store.upsert_document_by_source_url(_doc(long_url))


def test_a_hash_collision_ends_with_the_duplicate_error(
    store: PostgreSQLStore,
    url: str,
    rows: Callable[[], list[Any]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The index refuses the row, but no lookup finds the URL, as with two URLs of one MD5."""
    doc_id = store.upsert_document_by_source_url(_doc(url)).document_id
    lookups: list[str] = []
    monkeypatch.setattr(postgres, "_has_url", lambda norm: lookups.append(norm) or false())

    with pytest.raises(StoreDocumentDuplicateError) as caught:
        store.upsert_document_by_source_url(_doc(url, content="other"))

    assert len(lookups) == 1 + postgres.UPSERT_ATTEMPTS  # the check without a lock, then each try
    assert url not in str(caught.value)
    assert [tuple(row) for row in rows()] == [(doc_id, None, "C")]


@pytest.fixture(scope="module")
def filled_url() -> Iterator[str]:
    """App URL of an own database with many rows and fresh statistics.

    In the shared database, old statistics of other tests can change the plan.
    """
    with scratch_database("urlplan") as db:
        cfg = Config(str(REPO_ROOT / "alembic.ini"))
        cfg.set_main_option("script_location", str(REPO_ROOT / "migrations"))
        cfg.set_main_option("sqlalchemy.url", db.owner_url.replace("%", "%%"))
        command.upgrade(cfg, "head")
        engine = create_engine(db.owner_url, future=True)
        try:
            with engine.begin() as conn:
                conn.execute(MANY_ROWS, [{"tenant": None}, {"tenant": "up-a"}])
                conn.execute(text("ANALYZE legal_document"))
        finally:
            engine.dispose()
        yield db.app_url


@pytest.mark.parametrize("tenant", [None, "up-a"])
@pytest.mark.parametrize(
    "lookup", [_owned_row_by_url, partial(_unchanged_id_stmt, digest="0" * 64)], ids=["row", "same"]
)
def test_lookup_uses_the_unique_index(
    filled_url: str, lookup: Callable[..., Select[Any]], tenant: str | None
) -> None:
    """The planner picks the index by itself, as the app role with row level security."""
    engine = create_engine(filled_url, future=True)
    apply_tenant_rls(engine)
    try:
        statement = lookup("https://example.invalid/7", tenant).compile(
            engine, compile_kwargs={"literal_binds": True}
        )
        with tenant_context(tenant), engine.connect() as conn:
            plan = "\n".join(conn.execute(text(f"EXPLAIN {statement}")).scalars())
    finally:
        engine.dispose()

    assert "uq_legal_document_source_url_norm_tenant" in plan
    assert re.search(r"Index Cond: \(+md5\(", plan)


@pytest.mark.parametrize("method", ["save_document", "update_document"])
@pytest.mark.parametrize(
    ("change", "status"),
    [({"content": "C2"}, "needs_review"), ({"content": "C ", "title": "T2"}, "approved")],
)
def test_a_changed_text_loses_the_approval(
    store: PostgreSQLStore, url: str, method: str, change: dict[str, str], status: str
) -> None:
    doc_id = store.save_document(_doc(url))
    with principal_context(RequestPrincipal("admin@example.com", ADMIN)):
        store.approve(doc_id, expected_hash=text_digest("C"))

    if method == "save_document":
        store.save_document(_doc(url, id=doc_id, **change))
    else:
        store.update_document(doc_id, change)

    saved = store.get_document(doc_id)
    assert saved is not None
    assert saved["status"] == status

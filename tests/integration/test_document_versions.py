"""Document versions: a save by source URL writes Git and PostgreSQL together (ADR-0007).

Marked ``integration``: needs a live PostgreSQL. The Git repository is a temporary directory.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from factories.scratch_db import scratch_database
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError, ProgrammingError

from core.content_hash import content_hash, text_digest
from core.document_versions import VersionNotFoundError, VersionStoreError
from core.documents import SaveOutcome
from core.security import ADMIN, RequestPrincipal, principal_context
from plugins.relational_db.document_versions import PostgresVersionStore
from plugins.relational_db.postgres import PostgreSQLStore
from storage.git_versions import GitVersionRepository

pytestmark = pytest.mark.integration

DAYS = [f"2026-01-0{n}T00:00:00+00:00" for n in range(1, 6)]
OwnerSql = Callable[..., list[Any]]


@pytest.fixture
def repository(tmp_path: Path) -> GitVersionRepository:
    return GitVersionRepository(tmp_path / "versions")


@pytest.fixture
def store(postgres_url: str, repository: GitVersionRepository) -> Iterator[PostgreSQLStore]:
    plugin = PostgreSQLStore(version_repository=repository)
    plugin.initialize()
    yield plugin
    plugin.close()


@pytest.fixture
def versions(store: PostgreSQLStore) -> PostgresVersionStore:
    return store.version_store()


@pytest.fixture
def url(owner_sql: OwnerSql) -> Iterator[str]:
    value = f"https://example.invalid/versions/{uuid.uuid4().hex}"
    yield value
    for table in ("legal_document", "rejected_document"):
        owner_sql("", f"DELETE FROM {table} WHERE starts_with(source_url, :u)", u=value)  # noqa: S608


def _doc(url: str, content: str, day: int = 0) -> dict[str, Any]:
    return {
        "title": "T",
        "content": content,
        "source": "test",
        "source_url": url,
        "last_updated": DAYS[day],
    }


def _save(
    store: PostgreSQLStore, url: str, content: str, day: int = 0, tenant: str | None = None
) -> str:
    return store.upsert_document_by_source_url(_doc(url, content, day), tenant).document_id


def _save_at(
    store: PostgreSQLStore, url: str, content: str, when: str, tenant: str | None = None
) -> str:
    document = _doc(url, content) | {"last_updated": when}
    return store.upsert_document_by_source_url(document, tenant).document_id


def test_each_new_text_is_a_version(
    store: PostgreSQLStore, versions: PostgresVersionStore, url: str
) -> None:
    texts = ["Art. 1.", "Art. 1. ", "Art. 2.", "Art. 1."]
    doc_id = [_save(store, url, content, day) for day, content in enumerate(texts)][-1]

    found = versions.list_versions(doc_id)

    assert [v.number for v in found] == [3, 2, 1]
    assert [v.content_hash for v in found] == [
        content_hash(t) for t in ("Art. 1.", "Art. 2.", "Art. 1.")
    ]
    assert [v.created_at for v in found] == [datetime.fromisoformat(DAYS[n]) for n in (3, 2, 0)]


def test_diff_between_two_versions(
    store: PostgreSQLStore, versions: PostgresVersionStore, url: str
) -> None:
    _save(store, url, "wspólny\nstary\n")
    doc_id = _save(store, url, "wspólny\nnowy\n", 1)

    diff = versions.diff(doc_id, 1, 2)

    assert diff.text == "@@ -1,2 +1,2 @@\n wspólny\n-stary\n+nowy"
    assert (diff.old.number, diff.new.number, diff.truncated) == (1, 2, False)
    assert "-nowy" in versions.diff(doc_id, 2, 1).text
    with pytest.raises(VersionNotFoundError):
        versions.diff(doc_id, 1, 3)


def test_a_document_from_before_the_version_store_keeps_its_old_text(
    store: PostgreSQLStore, versions: PostgresVersionStore, url: str
) -> None:
    old = PostgreSQLStore()
    try:
        doc_id = _save(old, url, "stary")
    finally:
        old.close()
    assert versions.list_versions(doc_id) == []

    _save(store, url, "nowy", 1)

    assert [v.number for v in versions.list_versions(doc_id)] == [2, 1]
    assert versions.diff(doc_id, 1, 2).text.splitlines()[1:] == ["-stary", "+nowy"]


def test_a_failed_repository_saves_nothing_and_a_new_try_works(
    store: PostgreSQLStore,
    versions: PostgresVersionStore,
    url: str,
    repository: GitVersionRepository,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    doc_id = _save(store, url, "a")

    def broken(*_: object, **__: object) -> str:
        raise VersionStoreError("git commit-tree failed: exit code 1")

    with monkeypatch.context() as patch:
        patch.setattr(repository, "commit", broken)
        with pytest.raises(VersionStoreError):
            _save(store, url, "b", 1)
        with pytest.raises(VersionStoreError):
            _save(store, url + "/new", "b", 1)

    document = store.get_document(doc_id)
    assert document is not None
    assert document["content"] == "a"
    assert store.upsert_document_by_source_url(_doc(url, "b", 1)).outcome is SaveOutcome.UPDATED
    assert store.upsert_document_by_source_url(_doc(url + "/new", "b")).outcome is SaveOutcome.NEW
    assert len(versions.list_versions(doc_id)) == 2


def test_a_foreign_document_looks_like_a_missing_one(
    store: PostgreSQLStore, versions: PostgresVersionStore, url: str
) -> None:
    shared = _save(store, url, "a")
    _save(store, url, "b")
    own = _save(store, url, "a", tenant="ver-a")
    _save(store, url, "b", tenant="ver-a")

    assert len(versions.list_versions(shared, tenant_id="ver-b")) == 2
    assert len(versions.list_versions(own, tenant_id="ver-a")) == 2
    for tenant in ("ver-b", None):
        assert versions.list_versions(own, tenant_id=tenant) == []
        with pytest.raises(VersionNotFoundError):
            versions.diff(own, 1, 2, tenant_id=tenant)


def test_a_rejected_document_loses_its_versions(
    store: PostgreSQLStore, versions: PostgresVersionStore, url: str
) -> None:
    doc_id = _save(store, url, "a")
    with principal_context(RequestPrincipal("admin@example.com", ADMIN)):
        store.reject(doc_id)

    assert versions.list_versions(doc_id) == []


def test_parallel_saves_give_numbers_with_no_gap(
    store: PostgreSQLStore, versions: PostgresVersionStore, url: str
) -> None:
    with ThreadPoolExecutor(max_workers=5) as pool:
        ids = set(pool.map(lambda n: _save(store, url, f"v{n}"), range(10)))

    assert len(ids) == 1
    assert [v.number for v in versions.list_versions(ids.pop())] == list(range(10, 0, -1))


@pytest.mark.parametrize(
    "statement", ["UPDATE document_version SET number = 9", "DELETE FROM document_version"]
)
def test_the_app_role_cannot_change_a_version(postgres_url: str, statement: str) -> None:
    engine = create_engine(postgres_url, future=True)
    try:
        with pytest.raises(ProgrammingError, match="permission denied"), engine.begin() as conn:
            conn.execute(text(statement))
    finally:
        engine.dispose()


@pytest.mark.parametrize(
    ("column", "value", "constraint"),
    [
        ("number", 1, "uq_document_version_number"),
        ("number", 0, "ck_document_version_number_min"),
        ("content_hash", "X" * 64, "ck_document_version_hash"),
        ("commit_id", "--output=x", "ck_document_version_commit"),
    ],
)
def test_the_table_refuses_bad_values(
    store: PostgreSQLStore, url: str, owner_sql: OwnerSql, column: str, value: Any, constraint: str
) -> None:
    doc_id = _save(store, url, "a")
    row = {"doc": doc_id, "number": 2, "content_hash": "a" * 64, "commit_id": "b" * 40}

    with pytest.raises(IntegrityError, match=constraint):
        owner_sql(
            "",
            "INSERT INTO document_version (document_id, number, content_hash, commit_id, "
            "created_at) VALUES (:doc, :number, :content_hash, :commit_id, now())",
            **{**row, column: value},
        )


def test_downgrade_drops_the_table_and_upgrade_makes_it_again() -> None:
    root = Path(__file__).resolve().parents[2]
    with scratch_database("mig28") as db:
        cfg = Config(str(root / "alembic.ini"))
        cfg.set_main_option("script_location", str(root / "migrations"))
        cfg.set_main_option("sqlalchemy.url", db.owner_url.replace("%", "%%"))
        engine = create_engine(db.owner_url, future=True)
        try:
            for revision, exists in (("f28b6d0e1a42", True), ("e10a5c7d9f31", False)) * 2:
                move = command.upgrade if exists else command.downgrade
                move(cfg, revision)
                assert inspect(engine).has_table("document_version") is exists
        finally:
            engine.dispose()


def test_a_store_without_a_repository_has_no_version_reader(postgres_url: str) -> None:
    with pytest.raises(RuntimeError, match="version repository"):
        PostgreSQLStore().version_store()


def test_changes_are_newest_first_with_paging(
    store: PostgreSQLStore, versions: PostgresVersionStore, url: str
) -> None:
    # Dates after every other row of the shared database, so these are the newest.
    first = _save_at(store, url + "/a", "one", "2999-01-01T00:00:00+00:00")
    second = _save_at(store, url + "/b", "one", "2999-01-02T00:00:00+00:00")
    _save_at(store, url + "/a", "two", "2999-01-03T00:00:00+00:00")

    page = versions.list_changes(limit=2)
    older = versions.list_changes(offset=2, limit=1)

    assert [(c.document_id, c.number, c.is_new) for c in page.rows] == [
        (first, 2, False),
        (second, 1, True),
    ]
    assert page.has_more
    assert [(c.document_id, c.number, c.is_new) for c in older.rows] == [(first, 1, True)]
    change = page.rows[0]
    assert (change.title, change.source, change.shared) == ("T", "test", True)


def test_changes_show_own_and_shared_documents_only(
    store: PostgreSQLStore, versions: PostgresVersionStore, url: str
) -> None:
    tenants = [f"t-{uuid.uuid4().hex[:8]}" for _ in range(2)]
    own, foreign = (
        _save_at(store, url, name, "2999-02-01T00:00:00+00:00", name) for name in tenants
    )
    shared = _save_at(store, url, "shared", "2999-02-01T00:00:00+00:00")

    def seen(tenant: str | None) -> set[str]:
        rows = versions.list_changes(limit=3, tenant_id=tenant).rows
        return {c.document_id for c in rows} & {own, foreign, shared}

    assert seen(tenants[0]) == {own, shared}
    assert seen(tenants[1]) == {foreign, shared}
    assert seen(None) == {shared}
    by_id = {c.document_id: c for c in versions.list_changes(limit=3, tenant_id=tenants[0]).rows}
    assert (by_id[own].shared, by_id[shared].shared) == (False, True)


def test_changes_filter_by_source_and_area_with_paging(
    store: PostgreSQLStore, versions: PostgresVersionStore, url: str, owner_sql: OwnerSql
) -> None:
    source = f"src-{uuid.uuid4().hex[:8]}"
    tenants = [f"t-{uuid.uuid4().hex[:8]}" for _ in range(2)]

    def save(path: str, day: int, area: str, tenant: str | None = None, src: str = source) -> str:
        document = _doc(url + path, path) | {
            "source": src,
            "last_updated": f"2999-03-{day:02d}T00:00:00+00:00",
        }
        doc_id = store.upsert_document_by_source_url(document, tenant).document_id
        owner_sql("", "UPDATE legal_document SET area = :a WHERE id = :i", a=area, i=doc_id)
        return doc_id

    old = save("/old", 1, "taxes")
    own = save("/own", 2, "taxes", tenants[0])
    save("/foreign", 3, "taxes", tenants[1])
    save("/area", 4, "family")
    save("/source", 5, "taxes", src=source + "-b")

    def page(offset: int) -> tuple[list[str], bool]:
        found = versions.list_changes(
            offset=offset, limit=1, source=source, area="taxes", tenant_id=tenants[0]
        )
        return [c.document_id for c in found.rows], found.has_more

    assert page(0) == ([own], True)
    assert page(1) == ([old], False)
    assert page(2) == ([], False)


@pytest.mark.parametrize(("offset", "limit"), [(0, 0), (0, 51), (-1, 20)])
def test_changes_refuse_a_bad_page(versions: PostgresVersionStore, offset: int, limit: int) -> None:
    with pytest.raises(ValueError, match="out of range"):
        versions.list_changes(offset=offset, limit=limit)


def test_a_reader_gets_no_version_of_a_document_that_waits_for_review(
    store: PostgreSQLStore, versions: PostgresVersionStore, url: str
) -> None:
    tenant = f"ver-reader-{uuid.uuid4().hex[:8]}"
    doc_id = _save(store, url, "stary", tenant=tenant)
    _save(store, url, "nowy", day=1, tenant=tenant)

    def listed() -> bool:
        rows = versions.list_changes(limit=20, tenant_id=tenant, approved_only=True).rows
        return doc_id in [row.document_id for row in rows]

    assert not listed()
    assert versions.list_versions(doc_id, tenant_id=tenant, approved_only=True) == []
    with pytest.raises(VersionNotFoundError):
        versions.diff(doc_id, 1, 2, tenant_id=tenant, approved_only=True)
    # An admin still reads all of it.
    assert len(versions.list_versions(doc_id, tenant_id=tenant)) == 2

    with principal_context(RequestPrincipal(email="admin@example.com", role=ADMIN)):
        store.approve(doc_id, None, expected_hash=text_digest("nowy"))

    assert listed()
    assert len(versions.list_versions(doc_id, tenant_id=tenant, approved_only=True)) == 2
    assert versions.diff(doc_id, 1, 2, tenant_id=tenant, approved_only=True).text

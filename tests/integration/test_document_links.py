"""Integration tests: ``document_link`` rows of approved laws, as ``lawbyai_app``."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, date, datetime
from pathlib import Path

import httpx
import pytest
from alembic import command
from alembic.config import Config
from factories.db_probe import can_connect
from factories.scratch_db import scratch_database
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import ProgrammingError

import tasks.act_titles  # noqa: F401  (registers the task)
from agents.fetch.strategies.rest_api import RestApiStrategy
from agents.knowledge_graph import extract_links
from config.settings import get_settings
from core.content_hash import text_digest
from core.document_links import ActTitle, DocumentLink, LinkQueue, RelatedLaw
from core.law_versions.build import ArticleVersion, Status
from core.security import ADMIN, RequestPrincipal, principal_context, tenant_context
from plugins.relational_db.act_titles import PostgresActTitleStore
from plugins.relational_db.document_links import (
    PostgresDocumentLinkStore,
    PostgresLawLinkReader,
)
from plugins.relational_db.graph_sync import PostgresGraphSyncQueue, QueueItem
from plugins.relational_db.postgres import PostgreSQLStore, apply_tenant_rls
from tasks.celery_app import FETCH_ACT_TITLES, app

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
    title: str = "Ustawa",
) -> str:
    document_id = store.save_document(
        {
            "title": title,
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


def _cite(source: str, *targets: str | None) -> list[DocumentLink]:
    return [
        DocumentLink(f"{source}#art-1", "CITES", target, None if target else "no_year", "quote")
        for target in targets
    ]


def test_related_laws_of_a_tenant_hold_nothing_of_another_tenant(
    documents: PostgreSQLStore, links: PostgresDocumentLinkStore, postgres_url: str
) -> None:
    law, cited, citing, secret, absent = (f"DU/2024/389{n:02}" for n in range(5))
    engine = create_engine(postgres_url)
    apply_tenant_rls(engine)
    reader = PostgresLawLinkReader(engine)
    saved: list[tuple[str, str | None]] = []

    def save(eli: str, title: str, tenant: str | None = None, **kwargs: bool) -> str:
        saved.append((_save(documents, eli=eli, tenant=tenant, title=title, **kwargs), tenant))
        return saved[-1][0]

    def link(document_id: str, source: str, *targets: str | None) -> None:
        found = links.read_law(document_id)
        assert found is not None
        assert links.replace_links(found, _cite(source, *targets))

    def related(tenant: str, document_id: str) -> list[list[tuple[str, str | None, str | None]]]:
        with tenant_context(tenant):
            found = reader.related(document_id)
        if found is None:
            return []
        return [
            [(r.law_key, r.document_id, r.title) for r in side]
            for side in (found.outgoing, found.incoming)
        ]

    try:
        older = save(law, "Law")
        opened = save(law, "Law, newer")
        shared_cited = save(cited, "Cited")
        shared_citing = save(citing, "Citing")
        own_citing = save(citing, "Citing, own", "A")
        secret_id = save(secret, "Secret of A", "A")
        draft = save(cited, "Draft", approve=False)
        # Itself, an unresolved reference and a law that is not loaded.
        link(opened, law, cited, secret, absent, law, None)
        link(shared_citing, citing, law)
        link(secret_id, secret, law)

        seen_by_b = related("B", opened)
        assert seen_by_b == [
            [(cited, shared_cited, "Cited"), (secret, None, None), (absent, None, None)],
            [(citing, shared_citing, "Citing")],
        ]
        # The older copy shows the links of the newest one.
        assert related("B", older) == seen_by_b
        assert related("B", secret_id) == []
        assert related("B", draft) == []
        # The own copy of the citing law wins, and it has no links: the shared link is out.
        assert related("A", opened) == [
            [
                (cited, shared_cited, "Cited"),
                (secret, secret_id, "Secret of A"),
                (absent, None, None),
            ],
            [(secret, secret_id, "Secret of A")],
        ]
        link(own_citing, citing, law)
        assert (citing, own_citing, "Citing, own") in related("A", opened)[1]
        # A link from an older text, under another ELI id, does not count.
        link(shared_citing, "DU/2024/38999", law)
        assert related("B", opened) == [seen_by_b[0], []]
    finally:
        engine.dispose()
        for document_id, tenant in saved:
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


def test_related_laws_outside_documents_get_titles_and_queue_states(
    documents: PostgreSQLStore, links: PostgresDocumentLinkStore, postgres_url: str
) -> None:
    # New keys each run: a saved act cannot be deleted by the app role.
    run = uuid.uuid4().int % 90_000
    law, absent, gone, private = (f"DU/1001/{run * 10 + n}" for n in range(4))
    engine = create_engine(postgres_url)
    apply_tenant_rls(engine)
    reader, titles = PostgresLawLinkReader(engine), PostgresActTitleStore(engine)
    shared, own = _save(documents, eli=law), _save(documents, eli=law, tenant="A")
    try:
        for document_id, targets in ((shared, (absent, gone)), (own, (private,))):
            found = links.read_law(document_id)
            assert found is not None
            assert links.replace_links(found, _cite(law, *targets))
        # Only what shared documents cite is looked up, also when a tenant context is set.
        with tenant_context("A"):
            keys = titles.missing(1000)
        assert {absent, gone} <= set(keys)
        assert private not in keys

        titles.save(ActTitle(absent, None))
        titles.save(ActTitle(gone, None))
        assert not {absent, gone} & set(titles.missing(1000))  # tried again after a day
        titles.save(ActTitle(absent, "An act", text_pdf=True))
        with tenant_context("B"):
            related = reader.related(shared)
        assert related is not None
        assert related.outgoing == (
            RelatedLaw(absent, ("CITES",), None, "An act", text_pdf=True),
            RelatedLaw(gone, ("CITES",), None, None),
        )
        # The title of the article wordings comes first, from the newest build only.
        for build, title in enumerate(("Zzz, the old title", "Aaa, the new title")):
            wording = ArticleVersion(
                "1",
                0,
                date(2019, 1, 1),
                None,
                f"Text {build}.",
                Status.VERIFIED,
                law_title=title,
            )
            documents.law_version_store().save(gone, [wording], date(2025, 1, 1))
        with tenant_context("B"):
            dated = reader.related(shared)
        assert dated is not None
        assert RelatedLaw(gone, ("CITES",), None, "Aaa, the new title", dated=True) in (
            dated.outgoing
        )

        # Nothing has run the graph sync for these documents.
        assert related.outgoing_queue is LinkQueue.WAITING

        queue = PostgresGraphSyncQueue(engine)
        queue.failed(QueueItem(shared, 1), "GraphStoreError")
        with tenant_context("B"):
            related = reader.related(shared)
        assert related is not None
        assert related.outgoing_queue is LinkQueue.FAILED
    finally:
        engine.dispose()
        documents.delete_document(shared)
        documents.delete_document(own, "A")


def test_the_act_title_job_saves_what_the_sejm_answers(
    documents: PostgreSQLStore,
    links: PostgresDocumentLinkStore,
    postgres_url: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    law, target = "DU/2024/38860", f"DU/1000/{uuid.uuid4().int % 900_000}"
    document_id = _save(documents, eli=law)
    asked: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        key = request.url.path.removeprefix("/eli/acts/")
        asked.append(key)
        if key != target:
            return httpx.Response(404)
        body = {"ELI": key, "title": "Ustawa", "type": "Ustawa", "textHTML": True}
        return httpx.Response(200, json=body)

    # The network edge only: the source, its strategy and the store are the real ones.
    monkeypatch.setattr(
        RestApiStrategy,
        "_new_client",
        lambda self: httpx.Client(
            base_url=self._base, transport=httpx.MockTransport(answer), trust_env=False
        ),
    )
    try:
        found = links.read_law(document_id)
        assert found is not None
        assert links.replace_links(found, _cite(law, target))
        assert app.tasks[FETCH_ACT_TITLES].apply().get() >= 1
        assert target in asked
        engine = create_engine(postgres_url)
        with engine.connect() as connection:
            row = connection.execute(
                text("SELECT title, text_html, text_pdf FROM act_title WHERE law_key = :key"),
                {"key": target},
            ).one()
        engine.dispose()
        assert tuple(row) == ("Ustawa", True, False)
    finally:
        documents.delete_document(document_id)

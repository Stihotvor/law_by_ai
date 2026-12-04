"""Rejected URLs match by normalized form (source URL normalization).

Marked ``integration``: needs a live PostgreSQL. Skipped if it is unreachable.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from factories.db_probe import can_connect
from factories.scratch_db import scratch_database
from fakes.fetch import FAKE_SOURCE, FAKE_STRATEGY, FakeSource, FakeStrategy
from sqlalchemy import create_engine, text

from agents.fetch.contracts import DocumentRef
from agents.fetch.document_fetcher import DocumentFetcherAgent
from agents.fetch.errors import DocumentRejectedError
from agents.fetch.registry import Registry
from agents.fetch.sources.base import LegalSource, _validate_source
from agents.fetch.strategies.base import FetchStrategy
from config.settings import get_settings
from core.security import ADMIN, RequestPrincipal, principal_context
from core.source_url import normalize_source_url
from plugins.relational_db.postgres import (
    PostgreSQLStore,
    StoreDocumentNotFoundError,
    _rejected_by_norm_stmt,
)

pytestmark = pytest.mark.integration

PREVIOUS_REVISION = "e5a3c91d7b24"
REPO_ROOT = Path(__file__).resolve().parents[2]
ADMIN_EMAIL = "admin@example.com"
INDEX_NAME = "ix_rejected_document_source_url_norm"


@pytest.fixture(autouse=True)
def registries(monkeypatch: pytest.MonkeyPatch) -> None:
    """Swap in local registries holding the shared fakes (the network edge)."""
    sources: Registry[type[LegalSource]] = Registry("sources", _validate_source)
    strategies: Registry[type[FetchStrategy]] = Registry("strategies")
    sources.register(FAKE_SOURCE)(FakeSource)
    strategies.register(FAKE_STRATEGY)(FakeStrategy)
    monkeypatch.setattr("agents.fetch.document_fetcher.SOURCES", sources)
    monkeypatch.setattr("agents.fetch.document_fetcher.STRATEGIES", strategies)


@pytest.fixture
def token() -> Iterator[str]:
    """Unique path token; audit rows containing it are removed afterwards."""
    if not can_connect(get_settings().postgres_url):
        pytest.skip("PostgreSQL unavailable")
    value = uuid.uuid4().hex
    yield value
    # The app role cannot DELETE from rejected_document (append-only audit).
    engine = create_engine(get_settings().postgres_owner_url, future=True)
    with engine.begin() as conn:
        conn.execute(
            text("DELETE FROM rejected_document WHERE source_url LIKE :p"),
            {"p": f"%{value}%"},
        )
    engine.dispose()


@pytest.fixture
def store(token: str) -> Iterator[PostgreSQLStore]:
    s = PostgreSQLStore()
    s.initialize()
    yield s
    s.close()


def _alembic_config() -> Config:
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(REPO_ROOT / "migrations"))
    return cfg


def _doc_count(token: str) -> int:
    engine = create_engine(get_settings().postgres_url, future=True)
    with engine.connect() as conn:
        n = conn.execute(
            text("SELECT count(*) FROM legal_document WHERE source_url LIKE :p"),
            {"p": f"%{token}%"},
        ).scalar_one()
    engine.dispose()
    return int(n)


def _save(store: PostgreSQLStore, url: str) -> str:
    return store.save_document(
        {"title": "Do odrzucenia", "content": "Treść", "source": "test", "source_url": url}
    )


def _reject(store: PostgreSQLStore, document_id: str) -> None:
    with principal_context(RequestPrincipal(ADMIN_EMAIL, ADMIN)):
        store.reject(document_id)


def _norm_rows(document_id: str) -> list[tuple[str, str]]:
    engine = create_engine(get_settings().postgres_url, future=True)
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT source_url, source_url_norm FROM rejected_document WHERE document_id = :i"
            ),
            {"i": document_id},
        ).all()
    engine.dispose()
    return [(r[0], r[1]) for r in rows]


def _variants(base: str) -> list[str]:
    return [
        f"{base}/",
        base.replace("https://x.example", "https://X.Example"),
        f"{base}#s1",
        f"{base}?utm_source=m",
    ]


def test_variants_of_a_rejected_url_match(store: PostgreSQLStore, token: str) -> None:
    url = f"https://x.example/{token}/a"
    raw = f"HTTPS://X.Example/{token}/a/?utm_source=m#s1"
    doc_id = _save(store, raw)
    _reject(store, doc_id)

    rows = _norm_rows(doc_id)
    assert rows == [(raw, normalize_source_url(raw))]
    assert rows[0][1] != rows[0][0]
    assert store.is_rejected(url)
    for variant in _variants(url):
        assert store.is_rejected(variant), variant


def test_different_query_value_is_a_different_document(store: PostgreSQLStore, token: str) -> None:
    base = f"https://x.example/{token}/a"
    _reject(store, _save(store, f"{base}?id=3"))

    assert store.is_rejected(f"{base}?id=3")
    assert not store.is_rejected(f"{base}?id=4")


@pytest.fixture
def legacy_store() -> Iterator[tuple[PostgreSQLStore, str]]:
    """Scratch database with a raw legacy audit row at the previous revision, upgraded to head."""
    if not can_connect(get_settings().postgres_url):
        pytest.skip("PostgreSQL unavailable")
    raw = "HTTPS://X.Example/legacy/b/"
    with scratch_database("norm182") as db, pytest.MonkeyPatch.context() as mp:
        mp.setenv("POSTGRES_URL", db.app_url)
        mp.setenv("POSTGRES_OWNER_URL", db.owner_url)
        get_settings.cache_clear()
        cfg = _alembic_config()
        command.upgrade(cfg, PREVIOUS_REVISION)
        eng = create_engine(db.owner_url, future=True)
        with eng.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO rejected_document (document_id, source_url, admin, rejected_at) "
                    "VALUES ('legacy-1', :u, 'legacy', now())"
                ),
                {"u": raw},
            )
        eng.dispose()
        command.upgrade(cfg, "head")
        s = PostgreSQLStore()
        s.initialize()
        try:
            yield s, raw
        finally:
            s.close()
            get_settings.cache_clear()


def test_legacy_raw_audit_row_matches(legacy_store: tuple[PostgreSQLStore, str]) -> None:
    store, _ = legacy_store

    assert store.is_rejected("https://x.example/legacy/b")
    assert store.is_rejected("https://X.EXAMPLE/legacy/b/")


@pytest.mark.parametrize("bad", ["http://[::1", "", "http://x:99999/a"])
def test_malformed_url_does_not_raise(store: PostgreSQLStore, token: str, bad: str) -> None:
    _reject(store, _save(store, f"https://x.example/{token}/m"))

    assert store.is_rejected(bad) is False


def test_fetch_of_rejected_url_variant_raises(store: PostgreSQLStore, token: str) -> None:
    url = f"https://x.example/{token}/f"
    _reject(store, _save(store, url))
    before = _doc_count(token)

    for variant in _variants(url):
        ref = DocumentRef(source="fake", external_id=token, url=variant)
        with DocumentFetcherAgent(rejection=store) as agent, pytest.raises(DocumentRejectedError):
            agent.fetch_document("fake", ref)
    assert FakeStrategy.reads == []
    assert _doc_count(token) == before == 0


def test_lookup_uses_the_norm_index(store: PostgreSQLStore, token: str) -> None:
    _reject(store, _save(store, f"https://x.example/{token}/i"))
    engine = create_engine(get_settings().postgres_url, future=True)
    with engine.connect() as conn:
        conn.execute(text("SET enable_seqscan = off"))
        stmt = _rejected_by_norm_stmt(f"https://x.example/{token}/i")
        compiled = stmt.compile(dialect=conn.dialect, compile_kwargs={"literal_binds": True})
        plan = "\n".join(r[0] for r in conn.execute(text(f"EXPLAIN {compiled}")))
    engine.dispose()

    assert INDEX_NAME in plan
    assert "Seq Scan" not in plan


def test_reject_rolls_back_when_audit_insert_fails(store: PostgreSQLStore, token: str) -> None:
    doc_id = _save(store, f"https://x.example/{token}/r")

    def _boom(**_kwargs: object) -> None:
        raise RuntimeError("audit insert forced to fail")

    # Scoped: is_rejected below must run with the real RejectedDocument class.
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr("plugins.relational_db.postgres.RejectedDocument", _boom)
        with pytest.raises(RuntimeError, match="audit insert forced to fail"):
            _reject(store, doc_id)

    assert store.get_document(doc_id) is not None
    assert _norm_rows(doc_id) == []
    assert not store.is_rejected(f"https://x.example/{token}/r")


def test_whitespace_padded_input_matches_a_non_url_row(store: PostgreSQLStore, token: str) -> None:
    value = f"not a url {token}"
    _reject(store, _save(store, value))

    assert store.is_rejected(f"  {value}  ")


def test_unknown_url_is_not_rejected(store: PostgreSQLStore, token: str) -> None:
    assert store.is_rejected(f"https://y.example/{token}/b") is False


def test_second_reject_keeps_today_behavior(store: PostgreSQLStore, token: str) -> None:
    """The document is gone after the first reject: the second raises as before."""
    url = f"https://x.example/{token}/a"
    doc_id = _save(store, url)
    _reject(store, doc_id)

    with pytest.raises(StoreDocumentNotFoundError):
        _reject(store, doc_id)

    assert store.is_rejected(url)
    assert len(_norm_rows(doc_id)) == 1

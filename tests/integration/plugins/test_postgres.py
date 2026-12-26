"""Integration tests for the PostgreSQL store (issue #9, ADR-0014).

Marked ``integration`` because they need a live PostgreSQL instance. They are
excluded from the plain-``uv`` unit run (``pytest -m "not integration"``) and
run against the live stack via the docker ``test`` profile. Locally they are
skipped if ``POSTGRES_URL`` (or its defaults) is unreachable.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable

import pytest
from factories.db_probe import can_connect

from config.settings import get_settings
from plugins.relational_db.postgres import PostgreSQLStore

pytestmark = [
    pytest.mark.integration,
    pytest.mark.usefixtures("_postgres_available"),
]


@pytest.fixture
def plugin(tmp_path):
    """Fresh store as the app role (schema at head); the owner empties legal_document."""
    from sqlalchemy import create_engine, text

    p = PostgreSQLStore()
    p.initialize()
    # TRUNCATE needs the owner: lawbyai_app has DML grants only.
    engine = create_engine(get_settings().postgres_owner_url, future=True)
    with engine.begin() as conn:
        conn.execute(text("TRUNCATE legal_document CASCADE"))
    engine.dispose()
    yield p
    p.close()


@pytest.fixture
def _postgres_available():
    """Skip the whole module if PostgreSQL is unreachable."""
    if not can_connect(get_settings().postgres_url):
        pytest.skip("PostgreSQL unavailable", allow_module_level=True)


def test_store_initializes(tmp_path):
    p = PostgreSQLStore()
    p.initialize()
    assert p._initialized is True
    p.close()


def test_save_and_get_roundtrip(plugin, make_document: Callable):
    doc = make_document(title="Konstytucja RP", content="Krajowe źródło prawa.")
    doc_id = plugin.save_document(doc, tenant_id="tenant-7")

    fetched = plugin.get_document(doc_id, tenant_id="tenant-7")
    assert fetched is not None
    assert fetched["id"] == doc_id
    assert fetched["title"] == "Konstytucja RP"
    assert fetched["content"] == "Krajowe źródło prawa."
    assert fetched["source"] == doc["source"]
    assert fetched["source_url"] == doc["source_url"]
    assert fetched["metadata"] == doc["metadata"]
    assert fetched["is_processed"] is False
    assert fetched["tenant_id"] == "tenant-7"


def test_get_missing_returns_none(plugin):
    assert plugin.get_document("00000000-0000-0000-0000-000000000000") is None


def test_save_upserts_on_conflict(plugin, make_document: Callable):
    doc = make_document(title="Ustawa o VAT", content="Wersja pierwsza")
    doc_id = plugin.save_document(doc)

    doc["content"] = "Wersja druga"
    doc["is_processed"] = True
    plugin.save_document(doc)  # same id -> update

    fetched = plugin.get_document(doc_id)
    assert fetched["content"] == "Wersja druga"
    assert fetched["is_processed"] is True


@pytest.fixture
def make_document() -> Callable:
    """Factory for a minimal document dict (sans id; plugin generates one)."""

    def _factory(**overrides):
        base = {
            "title": "Untitled",
            "content": "Body",
            "source": "test",
            "source_url": f"https://example.invalid/{uuid.uuid4().hex}",
            "metadata": {"pages": 1, "language": "pl"},
            "is_processed": False,
        }
        return {**base, **overrides}

    return _factory


def test_search_matches_title_and_content(plugin, make_document: Callable):
    plugin.save_document(make_document(title="Kodeks cywilny", content="artykuły"))
    plugin.save_document(make_document(title="Inny akt", content="Kodeks karny"))
    plugin.save_document(make_document(title="Janusz", content="Nie dotyczy"))

    hits = plugin.search_documents("kodeks", limit=10)
    titles = sorted(h["title"] for h in hits)
    assert titles == ["Inny akt", "Kodeks cywilny"]


def test_search_limit_truncates(plugin, make_document: Callable):
    for i in range(5):
        plugin.save_document(make_document(title=f"Temat {i}", content="shared body"))
    hits = plugin.search_documents("shared", limit=3)
    assert len(hits) == 3


def test_get_recent_changes_orders_desc(plugin, make_document: Callable):
    plugin.save_document(make_document(title="Old", last_updated="2024-01-01T00:00:00+00:00"))
    plugin.save_document(make_document(title="New", last_updated="2025-06-06T12:00:00+00:00"))

    changes = plugin.get_recent_changes()
    titles = [c["title"] for c in changes]
    assert titles.index("New") < titles.index("Old")


def test_delete_removes_document(plugin, make_document: Callable):
    doc_id = plugin.save_document(make_document())
    assert plugin.get_document(doc_id) is not None

    plugin.delete_document(doc_id)
    assert plugin.get_document(doc_id) is None


def test_delete_missing_is_noop(plugin):
    plugin.delete_document("00000000-0000-0000-0000-000000000000")  # must not raise


def test_update_merge_fields(plugin, make_document: Callable):
    doc_id = plugin.save_document(make_document(title="Pierwotny", is_processed=False))
    plugin.update_document(doc_id, {"title": "Zaktualizowany", "is_processed": True})

    fetched = plugin.get_document(doc_id)
    assert fetched["title"] == "Zaktualizowany"
    assert fetched["is_processed"] is True
    # field not in update dict stays unchanged
    assert fetched["source"] == "test"


def test_update_missing_raises_keyerror(plugin):
    with pytest.raises(KeyError):
        plugin.update_document("00000000-0000-0000-0000-000000000000", {"title": "x"})


def test_store_reinitializes_idempotently(plugin):
    """initialize() checks the head again without error (already at head)."""
    plugin.initialize()
    assert plugin._initialized is True


def test_store_visible_via_platform_env(make_document: Callable):
    """Sanity: POSTGRES_URL (or its parts) drives the connection string."""
    url = get_settings().postgres_url
    assert url.startswith("postgresql")


@pytest.mark.parametrize("limit", [0, 101])
def test_get_recent_changes_refuses_a_limit_out_of_bounds(plugin, limit: int):
    with pytest.raises(ValueError, match="limit"):
        plugin.get_recent_changes(limit=limit)


def test_get_recent_changes_returns_at_most_limit_rows(plugin, make_document: Callable):
    for _ in range(3):
        plugin.save_document(make_document())
    assert len(plugin.get_recent_changes(limit=2)) == 2

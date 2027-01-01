"""Celery task ``save_upload`` with the real Redis slot, parsers and PostgreSQL store.

Marked ``integration``: needs a live PostgreSQL and Redis.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from typing import Any, cast

import pytest
from sqlalchemy import create_engine, text

from config.settings import get_settings
from core.security import ADMIN, RequestPrincipal, principal_context
from core.source_url import upload_url
from core.upload import SLOT_KEY, _client, digest_of, put_upload, release_upload, take_upload
from plugins.relational_db.postgres import PostgreSQLStore
from tasks import fetch

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("eager_celery")]


@pytest.fixture
def data(postgres_url: str) -> Iterator[bytes]:
    value = f"Art. 1. Przesłane pismo {uuid.uuid4().hex}.".encode()
    _client().delete(SLOT_KEY)
    yield value
    _client().delete(SLOT_KEY)
    engine = create_engine(get_settings().postgres_owner_url, future=True)
    url = upload_url(digest_of(value))
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM legal_document WHERE source_url = :u"), {"u": url})
        conn.execute(text("DELETE FROM rejected_document WHERE source_url = :u"), {"u": url})
    engine.dispose()


@pytest.fixture(autouse=True)
def store(postgres_url: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[PostgreSQLStore]:
    s = PostgreSQLStore()
    s.initialize()
    monkeypatch.setattr(fetch, "_make_store", lambda: s)
    monkeypatch.setattr(fetch, "queue_document_index", lambda doc, tenant: None)
    yield s
    s.close()


def _run(data: bytes) -> dict[str, str]:
    return cast(Any, fetch.save_upload).delay("pismo.txt", digest_of(data)).get()


def test_upload_is_saved_for_review_and_the_slot_is_freed(
    store: PostgreSQLStore, data: bytes
) -> None:
    assert put_upload(data)
    assert not put_upload(b"another")
    assert not release_upload(b"another")

    result = _run(data)

    assert result["status"] == "saved"
    row = store.get_document(result["document_id"])
    assert row is not None
    assert (row["source"], row["status"], row["title"]) == ("upload", "needs_review", "pismo")
    assert row["content"] == data.decode()
    assert take_upload(digest_of(data)) is None
    assert put_upload(data)
    assert _run(data)["status"] == "unchanged"


def test_rejected_file_stays_rejected(store: PostgreSQLStore, data: bytes) -> None:
    put_upload(data)
    document_id = _run(data)["document_id"]
    admin = RequestPrincipal(email="a@x.com", role=ADMIN)
    with principal_context(admin):
        store.reject(document_id)
    put_upload(data)

    assert _run(data) == {"status": "upload_rejected"}

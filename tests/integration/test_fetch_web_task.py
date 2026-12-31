"""Celery task ``fetch_web_page`` with the real fetcher and a real PostgreSQL store.

Only the network is fake: the HTTP transport and the name lookup.

Marked ``integration``: needs a live PostgreSQL. Skipped if it is unreachable.
"""

from __future__ import annotations

import socket
import uuid
from collections.abc import Iterator
from typing import Any, cast

import httpx
import pytest
from sqlalchemy import create_engine, text

from agents.fetch.web import build_web_fetcher
from config.settings import get_settings
from core.security import ADMIN, RequestPrincipal, principal_context
from plugins.relational_db.postgres import PostgreSQLStore
from tasks import fetch

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("eager_celery")]


def _rows(source_url: str) -> list[dict[str, Any]]:
    engine = create_engine(get_settings().postgres_owner_url, future=True)
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT source, title, content, status, tenant_id "
                "FROM legal_document WHERE source_url = :u"
            ),
            {"u": source_url},
        ).all()
    engine.dispose()
    return [dict(r._mapping) for r in rows]


@pytest.fixture(autouse=True)
def network(monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    """Fake site and DNS. The returned dict holds the page body, which a test may change."""
    page = {"body": "<title>Ulga</title><p>Ulga na dziecko</p>"}

    def site(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        if request.url.path.startswith("/inside"):
            return httpx.Response(302, headers={"location": "https://internal.test/x"})
        return httpx.Response(200, headers={"content-type": "text/html"}, content=page["body"])

    def resolve(host: str, *args: Any, **kwargs: Any) -> list[Any]:
        address = "10.0.0.7" if host == "internal.test" else "93.184.216.34"
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, 0))]

    monkeypatch.setattr("agents.fetch.strategies._hosts._getaddrinfo", resolve)
    monkeypatch.setattr(
        fetch, "build_web_fetcher", lambda: build_web_fetcher(httpx.MockTransport(site))
    )
    monkeypatch.setenv("WEB_MIN_INTERVAL", "0.01")
    return page


@pytest.fixture
def page_url(postgres_url: str) -> Iterator[str]:
    value = f"https://example.pl/{uuid.uuid4().hex}"
    yield value
    engine = create_engine(get_settings().postgres_owner_url, future=True)
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM legal_document WHERE source_url = :u"), {"u": value})
        conn.execute(text("DELETE FROM rejected_document WHERE source_url = :u"), {"u": value})
    engine.dispose()


@pytest.fixture(autouse=True)
def store(postgres_url: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[PostgreSQLStore]:
    s = PostgreSQLStore()
    s.initialize()
    monkeypatch.setattr(fetch, "_make_store", lambda: s)
    monkeypatch.setattr(fetch, "_queue_index", lambda *args: None)
    try:
        yield s
    finally:
        s.close()


def _run(url: str) -> dict[str, str]:
    return cast(Any, fetch.fetch_web_page).delay(url).get()


def test_page_arrives_for_review(page_url: str, network: dict[str, str]) -> None:
    result = _run(page_url)
    assert result["status"] == "saved"
    assert result["source_url"] == page_url
    [row] = _rows(page_url)
    assert row["source"] == "web"
    assert row["title"] == "Ulga"
    assert "Ulga na dziecko" in row["content"]
    assert row["status"] == "needs_review"
    assert row["tenant_id"] is None
    assert _run(page_url)["status"] == "unchanged"
    network["body"] = "<title>Ulga</title><p>Nowe</p>"
    assert _run(page_url)["status"] == "updated"


def test_redirect_to_a_private_host_is_blocked() -> None:
    assert _run("https://example.pl/inside")["status"] == "blocked"
    assert _rows("https://internal.test/x") == []


@pytest.mark.parametrize("url", ["https://internal.test/a", "http://example.pl/a"])
def test_refused_address(url: str) -> None:
    assert _run(url)["status"] in {"blocked", "invalid_url"}
    assert _rows(url) == []


def test_page_without_text(page_url: str, network: dict[str, str]) -> None:
    network["body"] = "<title>App</title><script>render()</script>"
    assert _run(page_url) == {"status": "empty", "source_url": page_url}
    assert _rows(page_url) == []


def test_rejected_url_is_not_fetched(page_url: str, store: PostgreSQLStore) -> None:
    saved = _run(page_url)
    with principal_context(RequestPrincipal(email="a@x.com", role=ADMIN)):
        store.reject(saved["document_id"])
    assert _run(page_url) == {"status": "skipped", "source_url": page_url}


def test_page_does_not_replace_a_document_of_a_legal_source(
    page_url: str, store: PostgreSQLStore
) -> None:
    store.upsert_document_by_source_url(
        {"title": "Act", "content": "Art. 1", "source": "sejm_eli", "source_url": page_url}
    )
    assert _run(page_url) == {"status": "other_source", "source_url": page_url}
    [row] = _rows(page_url)
    assert (row["source"], row["content"]) == ("sejm_eli", "Art. 1")

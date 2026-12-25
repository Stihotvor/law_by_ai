"""Celery task ``fetch_document`` through the real Sejm ELI source and PostgreSQL store.

Wiring under test: task -> fetcher -> ``SejmEliSource`` -> ``RestApiStrategy`` ->
parser -> ``PostgreSQLStore``. Only HTTP is fake (``httpx.MockTransport``).

Marked ``integration``: needs a live PostgreSQL. Skipped if it is unreachable.
"""

from __future__ import annotations

import json
import sys
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import create_engine, text

import agents.fetch.sources.sejm_eli  # noqa: F401  (registers the source and mapper)
from agents.fetch.sources.sejm_eli import SejmEliSource
from agents.fetch.strategies.rest_api import RestApiStrategy
from config.settings import get_settings
from core.security import ADMIN, RequestPrincipal, principal_context, tenant_context
from plugins.relational_db.postgres import PostgreSQLStore
from storage.git_versions import GitVersionRepository
from tasks import fetch
from tasks.celery_app import FETCH_DOCUMENT, app

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("eager_celery")]

_SOURCE = "sejm_eli"
_ELI = "DU/2024/1"
_API = "https://api.sejm.gov.pl/eli"
_META_URL = f"{_API}/acts/{_ELI}"
_TEXT_URL = f"{_API}/acts/{_ELI}/text.html"
_TITLE = "Ustawa testowa"
_MARKER = "Art. 1. Znacznik-testowy-sejm-7f3c."
_META = {
    "ELI": _ELI,
    "title": _TITLE,
    "type": "Ustawa",
    "textHTML": True,
    "textPDF": False,
    "promulgation": "2024-01-02",
}
_HTML = f"<html><body><h1>{_TITLE}</h1><p>{_MARKER}</p></body></html>"
_TENANT = f"tenant-{uuid.uuid4().hex}"


def _make_handler(requests: list[httpx.Request]) -> Callable[[httpx.Request], httpx.Response]:
    """Return a handler that logs each request and serves the Sejm act."""

    def handler(request: httpx.Request) -> httpx.Response:
        """Serve the meta and text of DU/2024/1; answer 404 to anything else."""
        requests.append(request)
        url = str(request.url)
        if request.method == "GET" and url == _META_URL:
            return httpx.Response(
                200,
                content=json.dumps(_META).encode(),
                headers={"content-type": "application/json"},
            )
        if request.method == "GET" and url == _TEXT_URL:
            return httpx.Response(
                200,
                content=_HTML.encode("utf-8"),
                headers={"content-type": "text/html; charset=utf-8"},
            )
        return httpx.Response(404)

    return handler


class _NoThrottle:
    """Throttle that never waits."""

    def wait(self) -> None:
        """Do not wait."""
        pass


def _rows(source_url: str) -> list[dict[str, Any]]:
    """Return the test tenant's ``legal_document`` rows with *source_url*."""
    engine = create_engine(get_settings().postgres_owner_url, future=True)
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT id, source_url, source, title, content, status, tenant_id, metadata "
                "FROM legal_document WHERE source_url = :u AND tenant_id = :t"
            ),
            {"u": source_url, "t": _TENANT},
        ).all()
    engine.dispose()
    return [dict(r._mapping) for r in rows]


def _cleanup(db_url: str) -> None:
    """Delete the test tenant's rows for the Sejm URLs."""
    engine = create_engine(db_url, future=True)
    with engine.begin() as conn:
        for url in (_TEXT_URL, _META_URL):
            conn.execute(
                text("DELETE FROM legal_document WHERE source_url = :u AND tenant_id = :t"),
                {"u": url, "t": _TENANT},
            )
    engine.dispose()


@pytest.fixture(autouse=True)
def requests(monkeypatch: pytest.MonkeyPatch) -> list[httpx.Request]:
    """Route the real ``RestApiStrategy`` client through a mock transport; return its log."""
    log: list[httpx.Request] = []
    handler = _make_handler(log)
    original = RestApiStrategy._new_client

    def new_client(self: RestApiStrategy) -> httpx.Client:
        """Build the real client with the mock transport."""
        self._transport = httpx.MockTransport(handler)
        return original(self)

    monkeypatch.setattr(RestApiStrategy, "_new_client", new_client)
    monkeypatch.setattr(
        "agents.fetch.strategies._hosts._getaddrinfo",
        lambda *a, **kw: [(2, 1, 6, "", ("8.8.8.8", 0))],
    )
    monkeypatch.setattr("agents.fetch.sources.sejm_eli._THROTTLE", _NoThrottle())
    return log


@pytest.fixture
def clean_db(postgres_url: str) -> Iterator[None]:
    """Remove the test tenant's rows for the Sejm URLs before and after the test."""
    _cleanup(get_settings().postgres_owner_url)
    yield
    _cleanup(get_settings().postgres_owner_url)


@pytest.fixture
def store(
    clean_db: None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> Iterator[PostgreSQLStore]:
    """Real store that the task gets from ``_make_store``, with a real Git repository."""
    s = PostgreSQLStore(version_repository=GitVersionRepository(tmp_path / "versions"))
    s.initialize()
    monkeypatch.setattr(fetch, "_store", None)
    monkeypatch.setattr(fetch, "_make_store", lambda: s)
    try:
        yield s
    finally:
        s.close()


def _run(external_id: str) -> Any:
    """Run the task for *external_id* as the test tenant; return its result."""
    return app.tasks[FETCH_DOCUMENT].delay(_SOURCE, external_id, tenant_id=_TENANT).get()


def test_task_fetches_and_saves_sejm_act(
    store: PostgreSQLStore, requests: list[httpx.Request]
) -> None:
    """A valid id is fetched over mocked HTTP and saved with the make_ref URL."""
    expected_url = RestApiStrategy(_API).make_ref(_SOURCE, _ELI).url
    assert expected_url == "https://api.sejm.gov.pl/eli/acts/DU/2024/1/text.html"

    result = _run(_ELI)

    assert result["status"] == "saved"
    assert result["source_url"] == expected_url
    rows = _rows(expected_url)
    assert len(rows) == 1
    row = rows[0]
    assert row["id"] == result["document_id"]
    assert row["source"] == _SOURCE
    assert row["title"] == _TITLE
    assert result["title"] == _TITLE
    assert _MARKER in row["content"]
    assert row["status"] == "needs_review"
    assert row["tenant_id"] == _TENANT
    assert row["metadata"]["eli"] == _ELI
    assert [str(r.url) for r in requests] == [_META_URL, _TEXT_URL]


def test_refetch_skips_the_same_text_and_records_a_change(
    store: PostgreSQLStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only a changed text is written. The markup and the layout may differ."""
    first = _run(_ELI)
    saved = _rows(_TEXT_URL)
    before = store.get_document(first["document_id"], _TENANT)
    module = sys.modules[__name__]

    monkeypatch.setattr(module, "_HTML", _HTML.replace("<h1>", '<h1 class="x">\n'))
    same = _run(_ELI)
    assert same == {**first, "status": "unchanged"}
    assert _rows(_TEXT_URL) == saved
    assert store.get_document(first["document_id"], _TENANT) == before

    monkeypatch.setattr(module, "_HTML", _HTML.replace("Art. 1.", "Art. 2."))
    changed = _run(_ELI)
    after = store.get_document(first["document_id"], _TENANT)
    assert changed == {**first, "status": "updated"}
    assert len(_rows(_TEXT_URL)) == 1
    assert before is not None
    assert after is not None
    assert "Art. 2." in after["content"]
    assert after["last_updated"] > before["last_updated"]
    diff = store.version_store().diff(first["document_id"], 1, 2, tenant_id=_TENANT)
    assert any(line.startswith("-") and "Art. 1." in line for line in diff.text.splitlines())
    assert any(line.startswith("+") and "Art. 2." in line for line in diff.text.splitlines())


def test_task_rejects_url_as_id_without_http(
    store: PostgreSQLStore, requests: list[httpx.Request]
) -> None:
    """A URL as the id gives status invalid and sends no request."""
    result = _run(_META_URL)

    assert result == {"status": "invalid", "external_id": _META_URL}
    assert requests == []
    assert _rows(_TEXT_URL) == []
    assert _rows(_META_URL) == []


@pytest.fixture
def clean_audit() -> Iterator[None]:
    """Remove the rejection rows of the act; only the owner role may delete them."""

    def clean() -> None:
        engine = create_engine(get_settings().postgres_owner_url, future=True)
        with engine.begin() as conn:
            conn.execute(
                text("DELETE FROM rejected_document WHERE source_url = :u"), {"u": _TEXT_URL}
            )
        engine.dispose()

    clean()
    yield
    clean()


def test_rejected_act_stays_rejected_through_every_url_form(
    store: PostgreSQLStore, requests: list[httpx.Request], clean_audit: None
) -> None:
    """The page maps a pasted URL to the id, so the task sees one canonical URL."""
    saved = _run(_ELI)
    with tenant_context(_TENANT), principal_context(RequestPrincipal("admin@example.com", ADMIN)):
        store.reject(saved["document_id"])
    requests.clear()

    for url in (
        _META_URL,
        f"{_META_URL}/text.pdf",
        "https://eli.gov.pl/eli/DU/2024/1/ogl",
        "https://eli.gov.pl/api/acts/DU/2024/1/text.html",
        "https://isap.sejm.gov.pl/isap.nsf/DocDetails.xsp?id=WDU20240000001",
    ):
        result = _run(SejmEliSource.to_external_id(url))
        assert result == {"status": "skipped", "source_url": _TEXT_URL}
    assert requests == []

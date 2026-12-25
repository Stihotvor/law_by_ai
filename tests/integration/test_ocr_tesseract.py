"""Local OCR with the real Tesseract and pdftoppm of the image, no network.

The fixtures ``tests/fixtures/scan.png`` and ``scan.pdf`` are synthetic: text pages drawn
with noise, blur and a small skew (see docs/design/local-tesseract-ocr/).
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Callable, Iterator
from io import BytesIO
from pathlib import Path
from typing import Any

import pytest
from fakes.fetch import FAKE_FETCHED_AT, FAKE_SOURCE, FAKE_STRATEGY, FakeSource, FakeStrategy
from PIL import Image
from sqlalchemy import create_engine, text

from agents.fetch.contracts import DocumentRef, FetchedDocument
from agents.fetch.document_fetcher import DocumentFetcherAgent
from agents.fetch.ocr.errors import OcrInputError, OcrProviderError
from agents.fetch.ocr.manager import get_ocr_manager
from agents.fetch.ocr.tesseract import TesseractOcrProvider
from agents.fetch.registry import Registry
from agents.fetch.sources.base import LegalSource, _validate_source
from agents.fetch.strategies.base import FetchStrategy
from config.settings import get_settings
from plugins.relational_db.postgres import PostgreSQLStore
from tasks import fetch
from tasks.celery_app import FETCH_DOCUMENT, app

pytestmark = pytest.mark.integration

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
CER_LIMIT = 0.08  # the threshold chosen in docs/evals/ocr-pl.md


def _distance(reference: str, found: str) -> int:
    """Levenshtein distance, as in scripts/eval_ocr.py."""
    previous = list(range(len(found) + 1))
    for i, expected in enumerate(reference, start=1):
        current = [i]
        for j, actual in enumerate(found, start=1):
            current.append(
                min(previous[j] + 1, current[-1] + 1, previous[j - 1] + (expected != actual))
            )
        previous = current
    return previous[-1]


def _cer(name: str, found: str) -> float:
    reference = (FIXTURES / f"{name}.txt").read_text(encoding="utf-8").strip()
    return _distance(reference, found) / len(reference)


@pytest.fixture
def ocr_on(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """OCR as an operator turns it on: only OCR_ENABLED is set."""
    monkeypatch.setenv("OCR_ENABLED", "true")
    monkeypatch.delenv("OCR_PROVIDER", raising=False)
    get_ocr_manager.cache_clear()
    yield
    get_ocr_manager.cache_clear()


@pytest.mark.usefixtures("ocr_on")
@pytest.mark.parametrize("name", ["scan.png", "scan.pdf"])
def test_scan_is_read_within_the_error_limit(name: str) -> None:
    parsed = DocumentFetcherAgent().parse_document((FIXTURES / name).read_bytes(), name)
    assert parsed.origin == "scan"
    rate = _cer(name, parsed.text)
    print(f"CER {name}: {rate:.4f}")
    assert rate <= CER_LIMIT


@pytest.fixture
def provider() -> TesseractOcrProvider:
    return TesseractOcrProvider(timeout=60.0, max_bytes=20 * 1024 * 1024)


def _png(size: int) -> bytes:
    buffer = BytesIO()
    Image.new("L", (size, size), 255).save(buffer, "PNG")
    return buffer.getvalue()


def test_truncated_image_is_an_error(provider: TesseractOcrProvider) -> None:
    data = (FIXTURES / "scan.png").read_bytes()
    with pytest.raises(OcrInputError, match="image cannot be read"):
        provider.ocr_image(data[: len(data) // 2], "image/png")


def test_decompression_bomb_stops_its_own_process(provider: TesseractOcrProvider) -> None:
    """900 million pixels in under 1 MB: over the memory limit of the program."""
    bomb = _png(30_000)
    assert len(bomb) < 1024 * 1024
    with pytest.raises(OcrInputError, match="image cannot be read"):
        provider.ocr_image(bomb, "image/png")


def test_blank_page_is_an_error(provider: TesseractOcrProvider) -> None:
    with pytest.raises(OcrProviderError, match="OCR returned no text"):
        provider.ocr_image(_png(800), "image/png")


Serve = Callable[[bytes, str], str]


@pytest.fixture
def serve(
    monkeypatch: pytest.MonkeyPatch, postgres_url: str, eager_celery: None
) -> Iterator[Serve]:
    """Make the fake source serve the given bytes; return the id to fetch."""
    body: list[tuple[bytes, str]] = []

    class ScanSource(FakeSource):
        def fetch_document(self, ref: DocumentRef) -> FetchedDocument:
            return FetchedDocument(
                meta=self.strategy.get_meta(ref),
                content=body[0][0],
                content_type=body[0][1],
                fetched_at=FAKE_FETCHED_AT,
            )

    sources: Registry[type[LegalSource]] = Registry("sources", _validate_source)
    strategies: Registry[type[FetchStrategy]] = Registry("strategies")
    sources.register(FAKE_SOURCE)(ScanSource)
    # The id has no known suffix, so the MIME type picks the parser.
    monkeypatch.setattr("fakes.fetch.FAKE_ID_PATTERN", re.compile(r"[0-9a-f]{32}"))
    strategies.register(FAKE_STRATEGY)(FakeStrategy)
    monkeypatch.setattr("agents.fetch.document_fetcher.SOURCES", sources)
    monkeypatch.setattr("agents.fetch.document_fetcher.STRATEGIES", strategies)
    store = PostgreSQLStore()
    store.initialize()
    monkeypatch.setattr(fetch, "_make_store", lambda: store)
    external_id = uuid.uuid4().hex

    def _serve(data: bytes, mime: str) -> str:
        body[:] = [(data, mime)]
        return external_id

    yield _serve
    store.close()
    engine = create_engine(get_settings().postgres_owner_url, future=True)
    with engine.begin() as conn:
        conn.execute(
            text("DELETE FROM legal_document WHERE source_url = :u"),
            {"u": f"{FakeSource.base_url}/{external_id}"},
        )
    engine.dispose()


def _fetch(external_id: str) -> Any:
    return app.tasks[FETCH_DOCUMENT].delay(FAKE_SOURCE, external_id, tenant_id="tenant-a").get()


def _rows(external_id: str) -> list[Any]:
    engine = create_engine(get_settings().postgres_url, future=True)
    with engine.connect() as conn:
        # Row level security hides the rows of a tenant until it is set.
        conn.execute(text("SELECT set_config('app.current_tenant', 'tenant-a', true)"))
        rows = conn.execute(
            text("SELECT content, status, metadata FROM legal_document WHERE source_url = :u"),
            {"u": f"{FakeSource.base_url}/{external_id}"},
        ).all()
    engine.dispose()
    return list(rows)


@pytest.mark.usefixtures("ocr_on")
@pytest.mark.parametrize(
    ("name", "mime"), [("scan.png", "image/png"), ("scan.pdf", "application/pdf")]
)
def test_task_saves_a_scan_for_review(serve: Serve, name: str, mime: str) -> None:
    external_id = serve((FIXTURES / name).read_bytes(), mime)
    assert _fetch(external_id)["status"] == "saved"
    [(content, status, metadata)] = _rows(external_id)
    assert _cer(name, content) <= CER_LIMIT
    assert status == "needs_review"
    assert metadata["origin"] == "scan"


@pytest.mark.usefixtures("ocr_on")
def test_task_saves_nothing_for_a_corrupt_scan(serve: Serve) -> None:
    external_id = serve((FIXTURES / "scan.png").read_bytes()[:3000], "image/png")
    with pytest.raises(OcrInputError, match="image cannot be read"):
        _fetch(external_id)
    assert _rows(external_id) == []

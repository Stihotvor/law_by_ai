"""Celery tasks that save a document: fetch one by id or web address, or read an upload.

A new source URL gives the ``saved`` status. A URL that the tenant has already
updates that row and gives the ``updated`` status. If the text is the same as in
that row, the task saves nothing and gives the ``unchanged`` status. Each new text is
also stored as a version (ADR-0007).

The fetcher builds the canonical document URL from the source and the id.
An id the source does not accept gives the ``invalid`` status.
A source that cannot build a ref from an id gives the ``unsupported`` status;
the task then fetches and saves nothing.

This module wires the fetcher to the store; ``agents.fetch`` never imports the store.
"""

from __future__ import annotations

import logging
import unicodedata
from datetime import UTC, datetime
from pathlib import PurePosixPath
from typing import Any, cast

from celery.signals import worker_process_shutdown

from agents.fetch.contracts import DocumentRef, FetchedDocument, ParsedText
from agents.fetch.document_fetcher import PARSE_ERRORS, DocumentFetcherAgent, RejectionChecker
from agents.fetch.errors import (
    DocumentRejectedError,
    FetchTransportError,
    InvalidReferenceError,
    RedirectNotAllowedError,
    SourceConfigError,
)
from agents.fetch.formats._safety import (
    CorruptDocumentError,
    EncryptedDocumentError,
    NoTextLayerError,
)
from agents.fetch.formats.base import (
    BinaryContentError,
    TextLimitError,
    UnsupportedFormatError,
)
from agents.fetch.ocr.errors import OcrConfigError, OcrDisabledError, OcrInputError
from agents.fetch.web import WebPage, WebSkip, build_web_fetcher
from agents.fetch.web.urls import canonical_web_url
from config.settings import get_settings
from core.documents import SaveOutcome
from core.source_url import UPLOAD_SOURCE, WEB_SOURCE, upload_url
from core.upload import MAX_UPLOAD_BYTES, UPLOAD_SUFFIXES, take_upload
from plugins.relational_db.postgres import (
    PostgreSQLStore,
    StoreDocumentRejectedError,
    StoreDocumentSourceError,
)
from storage.git_versions import GitVersionRepository
from tasks.celery_app import (
    FETCH_DOCUMENT,
    FETCH_WEB_PAGE,
    SAVE_UPLOAD,
    app,
    queue_document_index,
    request_tenant,
)

_log = logging.getLogger(__name__)

WEB_TIME_LIMIT = 180  # seconds; a backstop for parsing, which no fetch deadline covers
MAX_TITLE_CHARS = 512  # column legal_document.title (String(512))
UPLOAD_TITLE = "Uploaded file"  # title of a file whose name gives none
# Seconds. Above the OCR deadline for one document; the hard limit is the real stop,
# because the PDF and DOCX parsers report any error, also the soft limit, as damage.
UPLOAD_SOFT_LIMIT = int(get_settings().ocr_timeout) + 180
UPLOAD_HARD_LIMIT = UPLOAD_SOFT_LIMIT + 60
# Result status for a file that could not be read; the first class that matches wins.
_UNREADABLE: tuple[tuple[type[Exception], str], ...] = (
    (EncryptedDocumentError, "upload_encrypted"),
    (UnsupportedFormatError, "upload_ole"),  # a .docx that is an OLE container
    (CorruptDocumentError, "upload_damaged"),
    (BinaryContentError, "upload_damaged"),
    (TextLimitError, "upload_too_long"),
    (NoTextLayerError, "upload_empty"),
    (OcrDisabledError, "upload_scan_off"),
    (OcrConfigError, "upload_ocr_config"),
    (OcrInputError, "upload_damaged"),
)
MAX_RETRIES = 3  # retries after the first try; the failure handler runs after the last
RETRY_BACKOFF_MAX = 600  # seconds; caps the exponential wait between retries
# Task result status for each save outcome.
_STATUS = {
    SaveOutcome.NEW: "saved",
    SaveOutcome.UPDATED: "updated",
    SaveOutcome.UNCHANGED: "unchanged",
}


_store: PostgreSQLStore | None = None


def _make_store() -> PostgreSQLStore:
    """Return this worker process's store, built on first call."""
    # One store per worker process. Workers never migrate: the init service runs
    # `alembic upgrade head`, and the store only checks the schema head.
    # The worker pool (WORKER_POSTGRES_*) is resolved here, before initialize();
    # a bad value raises ValueError.
    # A failed build leaves _store as None, so the next task tries again.
    # Call only inside a task: never at import time or in the parent (pre-fork) process.
    global _store
    if _store is None:
        settings = get_settings()
        _store = PostgreSQLStore(
            pool=settings.worker_pool_config(),
            version_repository=GitVersionRepository(settings.document_versions_path),
        )
    return _store


@worker_process_shutdown.connect
def _close_store(**_: object) -> None:
    """Close this worker process's store at child exit; build nothing if there is none."""
    global _store
    if _store is None:
        return
    try:
        _store.close()
    except Exception:
        _log.warning("store close failed", exc_info=True)
    finally:
        _store = None


def _make_agent(rejection: RejectionChecker) -> DocumentFetcherAgent:
    """Build a fetcher agent that checks *rejection* before each fetch."""
    return DocumentFetcherAgent(rejection=rejection)


def _close_quietly(agent: DocumentFetcherAgent) -> None:
    """Close *agent*; log a close error as a warning instead of raising it."""
    try:
        agent.close()
    except Exception:
        _log.warning("fetch agent close failed", exc_info=True)


def _to_document(ref: DocumentRef, fetched: FetchedDocument, parsed: ParsedText) -> dict[str, Any]:
    """Build the dict that ``PostgreSQLStore.upsert_document_by_source_url`` stores."""
    metadata = fetched.meta.extra
    if parsed.origin == "scan":
        metadata = {**metadata, "origin": "scan"}  # tells the reviewer that OCR read the text
    return {
        "title": fetched.meta.title,
        "content": parsed.text,
        "source": ref.source,
        "source_url": ref.url,
        "last_updated": fetched.fetched_at,
        "metadata": metadata,
        "is_processed": False,
        "doc_type": fetched.meta.doc_type,
    }


def _queue_index(document_id: str, task: Any = None) -> None:
    """Queue the indexing; a queue error is logged, because the document is saved.

    The message carries the tenant that asked for the fetch, so its admins see a failure.
    The document stays pending (``is_processed`` is false) and the daily backfill takes it.
    """
    try:
        tenant = request_tenant(cast(Any, task or fetch_document).request)
        queue_document_index(document_id, tenant if isinstance(tenant, str) else None)
    except Exception as exc:
        _log.warning("index not queued for %s: %s", document_id, type(exc).__name__)


@app.task(
    name=FETCH_DOCUMENT,
    autoretry_for=(FetchTransportError,),
    dont_autoretry_for=(RedirectNotAllowedError,),
    retry_backoff=True,
    retry_backoff_max=RETRY_BACKOFF_MAX,
    retry_jitter=True,
    max_retries=MAX_RETRIES,
)
def fetch_document(source: str, external_id: str, tenant_id: str | None = None) -> dict[str, str]:
    """Fetch *external_id* from *source* and save it; skip it if an admin rejected it."""
    store = _make_store()
    agent = _make_agent(store)
    try:
        try:
            ref = agent.make_ref(source, external_id)
        except InvalidReferenceError:
            return {"status": "invalid", "external_id": external_id}
        except NotImplementedError:
            return {"status": "unsupported", "external_id": external_id}
        try:
            fetched = agent.fetch_document(source, ref, tenant_id=tenant_id)
        except DocumentRejectedError:
            return {"status": "skipped", "source_url": ref.url}
        parsed = agent.parse_document(fetched.content, ref.url, fetched.content_type)
    finally:
        _close_quietly(agent)
    try:
        saved = store.upsert_document_by_source_url(_to_document(ref, fetched, parsed), tenant_id)
    except StoreDocumentRejectedError:
        return {"status": "skipped", "source_url": ref.url}
    if saved.outcome is not SaveOutcome.UNCHANGED:
        _queue_index(saved.document_id)
    return {
        "status": _STATUS[saved.outcome],
        "document_id": saved.document_id,
        "source_url": ref.url,
        "title": fetched.meta.title,
    }


def _web_document(page: WebPage) -> dict[str, Any]:
    return {
        "title": (page.title or page.url)[:MAX_TITLE_CHARS],
        "content": page.text,
        "source": WEB_SOURCE,
        "source_url": page.url,
        "last_updated": page.fetched_at,
        "metadata": None,
        "is_processed": False,
        "doc_type": None,
    }


@app.task(
    name=FETCH_WEB_PAGE,
    soft_time_limit=WEB_TIME_LIMIT,
    autoretry_for=(FetchTransportError,),
    dont_autoretry_for=(RedirectNotAllowedError,),
    retry_backoff=True,
    retry_backoff_max=RETRY_BACKOFF_MAX,
    retry_jitter=True,
    max_retries=MAX_RETRIES,
)
def fetch_web_page(url: str, tenant_id: str | None = None) -> dict[str, str]:
    """Fetch the web page at *url* and save its text for review.

    Only a public ``https`` address is read, and robots.txt is obeyed. A URL that an admin
    rejected is skipped, also when a redirect leads to it.
    """
    address = canonical_web_url(url)
    if address is None:
        return {"status": "invalid_url"}
    store = _make_store()
    if store.is_rejected(address):
        return {"status": "skipped", "source_url": address}
    try:
        with build_web_fetcher() as fetcher:
            page = fetcher.fetch(address)
    except SourceConfigError:
        return {"status": "blocked", "source_url": address}
    if isinstance(page, WebSkip):
        return {"status": page.reason, "source_url": page.url}
    final = page.url
    if store.is_rejected(final):
        return {"status": "skipped", "source_url": final}
    if page.text.strip() in ("", page.title):
        return {"status": "empty", "source_url": final}
    document = _web_document(page)
    try:
        saved = store.upsert_document_by_source_url(document, tenant_id)
    except StoreDocumentRejectedError:
        return {"status": "skipped", "source_url": final}
    except StoreDocumentSourceError:
        return {"status": "other_source", "source_url": final}
    if saved.outcome is not SaveOutcome.UNCHANGED:
        _queue_index(saved.document_id, fetch_web_page)
    return {
        "status": _STATUS[saved.outcome],
        "document_id": saved.document_id,
        "source_url": final,
        "title": document["title"],
    }


def _upload_title(name: str) -> str:
    """The file name without its suffix and control characters."""
    stem = PurePosixPath(name).stem
    kept = "".join(ch for ch in stem if unicodedata.category(ch)[0] != "C").strip()
    return kept[:MAX_TITLE_CHARS] or UPLOAD_TITLE


def _read_upload(store: PostgreSQLStore, data: bytes, suffix: str) -> ParsedText | str:
    """Return the text of *data*, or the status that says why there is none."""
    agent = _make_agent(store)
    try:
        # A fixed name: the parser is chosen by the suffix, and "?" or "#" would cut it.
        parsed = agent.parse_document(data, f"file{suffix}")
    except PARSE_ERRORS as exc:
        _log.warning("upload not read: %s", type(exc).__name__)
        for kind, status in _UNREADABLE:
            if isinstance(exc, kind):
                return status
        return "upload_ocr_failed"
    finally:
        _close_quietly(agent)
    return parsed if parsed.text.strip() else "upload_empty"


@app.task(name=SAVE_UPLOAD, soft_time_limit=UPLOAD_SOFT_LIMIT, time_limit=UPLOAD_HARD_LIMIT)
def save_upload(name: str, digest: str, tenant_id: str | None = None) -> dict[str, str]:
    """Read the uploaded file with *digest* and save its text for review.

    The bytes wait in Redis (``core.upload``) and are not kept, so there is no retry.
    """
    data = take_upload(digest)
    if data is None:
        return {"status": "upload_expired"}
    suffix = PurePosixPath(name).suffix.lower()
    if suffix not in UPLOAD_SUFFIXES:
        return {"status": "upload_format"}
    if len(data) > MAX_UPLOAD_BYTES:
        return {"status": "upload_too_big"}
    url = upload_url(digest)
    store = _make_store()
    if store.is_rejected(url):
        return {"status": "upload_rejected"}
    parsed = _read_upload(store, data, suffix)
    if isinstance(parsed, str):
        return {"status": parsed}
    title = _upload_title(name)
    document: dict[str, Any] = {
        "title": title,
        "content": parsed.text,
        "source": UPLOAD_SOURCE,
        "source_url": url,
        "last_updated": datetime.now(UTC),
        "metadata": {"origin": "scan"} if parsed.origin == "scan" else None,
        "is_processed": False,
        "doc_type": None,
    }
    try:
        saved = store.upsert_document_by_source_url(document, tenant_id)
    except StoreDocumentRejectedError:
        return {"status": "upload_rejected"}
    if saved.outcome is not SaveOutcome.UNCHANGED:
        _queue_index(saved.document_id, save_upload)
    return {
        "status": _STATUS[saved.outcome],
        "document_id": saved.document_id,
        "source_url": url,
        "title": title,
    }

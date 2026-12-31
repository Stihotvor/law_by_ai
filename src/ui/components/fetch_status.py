"""Streamlit-free text rules for the Fetch page."""

from collections.abc import Mapping

from core.source_url import UPLOAD_NOTE, is_upload_url
from core.upload import MAX_UPLOAD_MB

# Seconds between status polls: short enough to feel live, long enough to spare the backend.
POLL_SECONDS = 2
# Seconds after which a still-queued task gets the "waiting for a worker" text.
QUEUED_SECONDS = 30
# Seconds after which polling stops and the task is treated as possibly expired.
EXPIRE_SECONDS = 120

_DEFAULT_FAILURE = "Fetch failed."
_NOT_GIVEN = "(not given)"

# Exact class names only: a rebuilt class (after pickling) never matches isinstance.
_FAILURE_TEXTS: dict[str, str] = {
    "DocumentNotFoundError": "The source has no such document.",
    "FetchTransportError": "The source is not reachable.",
    "RedirectNotAllowedError": "The source is not reachable.",
    "ResponseTooLargeError": "The document is too large.",
    "PayloadError": "The source sent data we cannot read.",
    "SourceConfigError": "The source is not configured.",
}

# Results with one fixed text; True marks an error.
_PLAIN_TEXTS: dict[object, tuple[str, bool]] = {
    "invalid": ("Invalid document id for this source.", True),
    "unsupported": ("This source does not support fetch by id.", True),
    "skipped": ("An admin rejected this document before. It was not fetched again.", False),
    "invalid_url": ("Enter an https address without a user name or port.", True),
    "blocked": ("This address is not on the public internet, so it is not fetched.", True),
    "robots_disallowed": ("The site does not allow this page to be fetched.", True),
    "robots_unavailable": ("The rules of the site could not be read. Try again later.", True),
    "unsupported_content_type": ("The address is not a web page.", True),
    "unsupported_encoding": ("The site sends the page compressed, which is not read.", True),
    "empty": ("The page has no text to save.", True),
    "other_source": ("A legal source already saved this address. Fetch it from there.", True),
    "upload_expired": ("The file waited too long and was dropped. Upload it again.", True),
    "upload_format": ("This kind of file is not read.", True),
    "upload_too_big": (f"The file is larger than {MAX_UPLOAD_MB} MB.", True),
    "upload_rejected": ("An admin rejected this file before. It was not saved.", False),
    "upload_encrypted": ("The file is protected with a password, so it cannot be read.", True),
    "upload_ole": ("The file has a password or is an old Word file, so it cannot be read.", True),
    "upload_damaged": ("The file is damaged or is not of the kind its name says.", True),
    "upload_too_long": ("The text of the file is too long.", True),
    "upload_empty": ("The file has no text to save.", True),
    "upload_scan_off": ("The file is a scan, and reading scans (OCR) is off.", True),
    "upload_ocr_config": ("Reading scans (OCR) is not set up correctly on this server.", True),
    "upload_ocr_failed": ("The scan could not be read.", True),
}

_SAVED_TEXTS: dict[object, str] = {
    "saved": "Saved",
    "updated": "Updated the document that was saved before",
    "unchanged": "Nothing was saved, because the text did not change",
}


def failure_text(exc: object) -> str:
    """Return a fixed reason for a failed task. Never reads the message or args."""
    return _FAILURE_TEXTS.get(type(exc).__name__, _DEFAULT_FAILURE)


def wait_text(elapsed: float) -> tuple[str, bool]:
    """Return the PENDING text and True when polling must stop."""
    if elapsed < QUEUED_SECONDS:
        return "Queued.", False
    if elapsed < EXPIRE_SECONDS:
        return (
            "Waiting for a worker. If this lasts, the task may have expired.",
            False,
        )
    return (
        "No result yet. The task may have expired. Press Refresh status or fetch again.",
        True,
    )


def _field(payload: Mapping[str, object], key: str) -> object:
    value = payload.get(key)
    return _NOT_GIVEN if value is None else value


def result_text(payload: Mapping[str, object]) -> tuple[str, bool]:
    """Return a plain result text and True when the text is an error."""
    status = payload.get("status")
    if status in _PLAIN_TEXTS:
        return _PLAIN_TEXTS[status]
    if status in _SAVED_TEXTS:
        document_id = _field(payload, "document_id")
        source_url = _field(payload, "source_url")
        # Results queued before the title was added have none.
        title = payload.get("title")
        text = _SAVED_TEXTS[status]
        saved = f"{text}: {title}." if isinstance(title, str) and title else f"{text}."
        if isinstance(source_url, str) and is_upload_url(source_url):
            source = UPLOAD_NOTE
        else:
            source = f"Source: {source_url}"
        return f"{saved} Document id: {document_id}. {source}.", False
    return "Fetch finished.", False

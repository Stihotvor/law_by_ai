"""Streamlit-free text rules for the Fetch page."""

from collections.abc import Mapping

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
    if status == "invalid":
        return "Invalid document id for this source.", True
    if status == "unsupported":
        return "This source does not support fetch by id.", True
    if status == "skipped":
        return "An admin rejected this document before. It was not fetched again.", False
    if status in _SAVED_TEXTS:
        document_id = _field(payload, "document_id")
        source_url = _field(payload, "source_url")
        # Results queued before the title was added have none.
        title = payload.get("title")
        text = _SAVED_TEXTS[status]
        saved = f"{text}: {title}." if isinstance(title, str) and title else f"{text}."
        return f"{saved} Document id: {document_id}. Source: {source_url}.", False
    return "Fetch finished.", False

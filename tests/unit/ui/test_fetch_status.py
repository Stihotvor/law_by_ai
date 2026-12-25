"""Unit tests for the pure Fetch page text rules."""

import pytest

from agents.fetch import errors
from ui.components.fetch_status import failure_text, result_text, wait_text

_MAPPED = {
    "DocumentNotFoundError": "The source has no such document.",
    "FetchTransportError": "The source is not reachable.",
    "RedirectNotAllowedError": "The source is not reachable.",
    "ResponseTooLargeError": "The document is too large.",
    "PayloadError": "The source sent data we cannot read.",
    "SourceConfigError": "The source is not configured.",
}
_EXPIRED = "No result yet. The task may have expired. Press Refresh status or fetch again."
_WAITING = "Waiting for a worker. If this lasts, the task may have expired."


@pytest.mark.parametrize("name", sorted(_MAPPED))
def test_failure_text_mapped_real_class(name: str) -> None:
    assert failure_text(getattr(errors, name)("x")) == _MAPPED[name]


@pytest.mark.parametrize("name", sorted(_MAPPED))
def test_failure_text_mapped_rebuilt_class(name: str) -> None:
    rebuilt = type(name, (Exception,), {})
    assert failure_text(rebuilt("x")) == _MAPPED[name]


def test_failure_text_unmapped() -> None:
    assert failure_text(ValueError("x")) == "Fetch failed."


def test_failure_text_subclass_not_in_map() -> None:
    class OtherTransportError(errors.FetchTransportError):
        pass

    assert failure_text(OtherTransportError("x")) == "Fetch failed."


def test_failure_text_none() -> None:
    assert failure_text(None) == "Fetch failed."


def test_failure_text_string() -> None:
    assert failure_text("PayloadError") == "Fetch failed."


def test_failure_text_no_message_leak() -> None:
    exc = errors.PayloadError("http://internal-host/x")
    assert "internal-host" not in failure_text(exc)


@pytest.mark.parametrize(
    ("elapsed", "text", "stop"),
    [
        (0, "Queued.", False),
        (29.9, "Queued.", False),
        (30, _WAITING, False),
        (119.9, _WAITING, False),
        (120, _EXPIRED, True),
        (500, _EXPIRED, True),
    ],
)
def test_wait_text_boundaries(elapsed: float, text: str, stop: bool) -> None:
    assert wait_text(elapsed) == (text, stop)


def test_result_text_saved() -> None:
    payload = {"status": "saved", "document_id": "d1", "source_url": "http://s/1"}
    assert result_text(payload) == ("Saved. Document id: d1. Source: http://s/1.", False)


def test_result_text_updated() -> None:
    payload = {"status": "updated", "document_id": "d1", "source_url": "http://s/1"}
    assert result_text(payload) == (
        "Updated the document that was saved before. Document id: d1. Source: http://s/1.",
        False,
    )


def test_result_text_unchanged() -> None:
    payload = {"status": "unchanged", "document_id": "d1", "source_url": "http://s/1"}
    assert result_text(payload) == (
        "Nothing was saved, because the text did not change. Document id: d1. Source: http://s/1.",
        False,
    )


def test_result_text_updated_with_title() -> None:
    payload = {"status": "updated", "document_id": "d1", "source_url": "u", "title": "Ustawa"}
    assert result_text(payload) == (
        "Updated the document that was saved before: Ustawa. Document id: d1. Source: u.",
        False,
    )


def test_result_text_saved_with_title() -> None:
    payload = {"status": "saved", "document_id": "d1", "source_url": "u", "title": "Ustawa"}
    assert result_text(payload) == ("Saved: Ustawa. Document id: d1. Source: u.", False)


@pytest.mark.parametrize("title", [None, "", 7])
def test_result_text_saved_without_usable_title(title: object) -> None:
    payload = {"status": "saved", "document_id": "d1", "source_url": "u", "title": title}
    assert result_text(payload) == ("Saved. Document id: d1. Source: u.", False)


def test_result_text_skipped() -> None:
    assert result_text({"status": "skipped"}) == (
        "An admin rejected this document before. It was not fetched again.",
        False,
    )


def test_result_text_invalid() -> None:
    assert result_text({"status": "invalid"}) == (
        "Invalid document id for this source.",
        True,
    )


def test_result_text_unsupported() -> None:
    assert result_text({"status": "unsupported"}) == (
        "This source does not support fetch by id.",
        True,
    )


def test_result_text_unknown() -> None:
    assert result_text({"status": "weird"}) == ("Fetch finished.", False)


def test_result_text_missing_fields() -> None:
    assert result_text({"status": "saved"}) == (
        "Saved. Document id: (not given). Source: (not given).",
        False,
    )
    assert result_text({}) == ("Fetch finished.", False)

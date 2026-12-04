from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from agents.fetch.web import WebPage, WebSkip


def test_web_page_holds_four_fields() -> None:
    at = datetime(2026, 1, 1, tzinfo=UTC)

    page = WebPage(title="T", text="x", url="https://a.pl/p", fetched_at=at)

    assert (page.title, page.text, page.url, page.fetched_at) == ("T", "x", "https://a.pl/p", at)


def test_naive_time_is_refused() -> None:
    with pytest.raises(ValidationError):
        WebPage(title="T", text="x", url="https://a.pl/p", fetched_at=datetime(2026, 1, 1))


def test_web_skip_holds_reason() -> None:
    result = WebSkip(reason="robots_disallowed", url="https://a.pl/p")

    assert result.reason == "robots_disallowed"


def test_unknown_skip_reason_is_refused() -> None:
    with pytest.raises(ValidationError):
        WebSkip(reason="other", url="https://a.pl/p")  # type: ignore[arg-type]

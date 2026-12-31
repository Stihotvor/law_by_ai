"""Tests for the Documents page list types and argument check."""

import dataclasses
import re
from datetime import UTC, date, datetime

import pytest

from core import documents
from core.documents import (
    DocumentFilters,
    DocumentPage,
    DocumentSummary,
    check_list_args,
    updated_range,
)
from data.models import DocumentStatus


def _ok(**over: object) -> None:
    args: dict[str, object] = {
        "query": "",
        "source": None,
        "status": None,
        "offset": 0,
        "limit": 10,
    }
    args.update(over)
    check_list_args(**args)  # type: ignore[arg-type]


@pytest.mark.parametrize("limit", [1, 50])
def test_limit_ok(limit: int) -> None:
    _ok(limit=limit)


@pytest.mark.parametrize("limit", [0, 51, True])
def test_limit_bad(limit: object) -> None:
    with pytest.raises(ValueError, match="limit"):
        _ok(limit=limit)


@pytest.mark.parametrize("offset", [0, 10000])
def test_offset_ok(offset: int) -> None:
    _ok(offset=offset)


@pytest.mark.parametrize("offset", [-1, 10001, False])
def test_offset_bad(offset: object) -> None:
    with pytest.raises(ValueError, match="offset"):
        _ok(offset=offset)


def test_query_bounds() -> None:
    _ok(query="a" * 200)
    _ok(query="   ")
    with pytest.raises(ValueError, match="query"):
        _ok(query="a" * 201)
    with pytest.raises(ValueError, match="query"):
        _ok(query="a\x00b")


def test_source_bounds() -> None:
    _ok(source="a" * 256)
    with pytest.raises(ValueError, match="source"):
        _ok(source="a" * 257)
    with pytest.raises(ValueError, match="source"):
        _ok(source="")


def test_status() -> None:
    for s in DocumentStatus:
        _ok(status=s.value)
    with pytest.raises(ValueError, match="status"):
        _ok(status="rejected")


def test_area() -> None:
    for area in documents.ALLOWED_AREAS:
        _ok(area=area)
    with pytest.raises(ValueError, match="area"):
        _ok(area="topsecretarea")


def test_allowed_statuses_match_enum() -> None:
    assert set(documents.ALLOWED_STATUSES) == {s.value for s in DocumentStatus}


def test_error_has_name_not_value() -> None:
    secret = "secret-value-" + "x" * 300
    with pytest.raises(ValueError, match="query") as exc:
        _ok(query=secret)
    assert "query" in str(exc.value)
    assert "secret-value" not in str(exc.value)
    with pytest.raises(ValueError, match="status") as exc2:
        _ok(status="topsecretstatus")
    assert "topsecretstatus" not in str(exc2.value)


def test_summary_has_no_tenant_id() -> None:
    names = {f.name for f in dataclasses.fields(DocumentSummary)}
    assert "tenant_id" not in names
    assert names == {"id", "title", "source", "status", "last_updated", "shared"}


def test_page_is_frozen() -> None:
    row = DocumentSummary("1", "t", "s", "approved", datetime.now(UTC), True)
    page = DocumentPage(rows=(row,), total=1)
    with pytest.raises(dataclasses.FrozenInstanceError):
        page.total = 2  # type: ignore[misc]


# --- DocumentFilters ----------------------------------------------------------------

_EARLY = datetime(2026, 1, 1, tzinfo=UTC)
_LATE = datetime(2026, 2, 1, tzinfo=UTC)


def test_filters_default_to_not_set() -> None:
    assert all(value is None for value in dataclasses.asdict(DocumentFilters()).values())


def test_filters_accept_valid_values() -> None:
    filters = DocumentFilters(
        area="taxes",
        jurisdiction="PL",
        doc_type="x" * documents.MAX_DOC_TYPE_CHARS,
        status="approved",
        updated_from=_EARLY,
        updated_before=_LATE,
    )
    assert filters.area == "taxes"


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("area", "tax"),
        ("area", ""),
        ("area", 1),
        ("jurisdiction", ""),
        ("jurisdiction", "x" * (documents.MAX_JURISDICTION_CHARS + 1)),
        ("doc_type", ""),
        ("doc_type", "a\x00b"),
        ("doc_type", 5),
        ("doc_type", "x" * (documents.MAX_DOC_TYPE_CHARS + 1)),
        ("status", "bogus"),
        ("updated_from", datetime(2026, 1, 1)),
        ("updated_before", "2026-01-01"),
    ],
)
def test_filters_reject_bad_values_by_name(name: str, value: object) -> None:
    with pytest.raises(ValueError, match=name) as error:
        DocumentFilters(**{name: value})  # type: ignore[arg-type]
    assert not isinstance(value, str) or len(value) < 3 or value not in str(error.value)


@pytest.mark.parametrize("before", [_EARLY, datetime(2025, 1, 1, tzinfo=UTC)])
def test_filters_need_an_ordered_range(before: datetime) -> None:
    with pytest.raises(ValueError, match=r"^updated_from must be before updated_before$"):
        DocumentFilters(updated_from=_EARLY, updated_before=before)


def test_areas_are_the_charter_areas() -> None:
    assert {"family", "child_care", "taxes", "anti_discrimination"} == documents.ALLOWED_AREAS


@pytest.mark.parametrize(
    ("over", "message"),
    [
        ({"query": 5}, "query must be a string"),
        ({"query": None}, "query must be a string"),
        ({"query": "a" * 201}, "query is invalid"),
        ({"query": "a\x00b"}, "query is invalid"),
        ({"source": ""}, "source is invalid"),
        ({"source": "a" * 257}, "source is invalid"),
        ({"source": 5}, "source is invalid"),
        ({"status": "rejected"}, "status is invalid"),
        ({"status": 5}, "status is invalid"),
        ({"offset": "1"}, "offset must be an integer"),
        ({"offset": True}, "offset must be an integer"),
        ({"offset": -1}, "offset out of range"),
        ({"offset": 10001}, "offset out of range"),
        ({"limit": 1.5}, "limit must be an integer"),
        ({"limit": True}, "limit must be an integer"),
        ({"limit": 0}, "limit out of range"),
        ({"limit": 51}, "limit out of range"),
    ],
)
def test_error_message_is_exact(over: dict[str, object], message: str) -> None:
    with pytest.raises(ValueError, match=f"^{re.escape(message)}$"):
        _ok(**over)


def test_shortest_source_is_ok() -> None:
    _ok(source="a")


@pytest.mark.parametrize(
    ("over", "message"),
    [
        ({"area": "tax"}, "area is invalid"),
        ({"jurisdiction": ""}, "jurisdiction is invalid"),
        ({"doc_type": ""}, "doc_type is invalid"),
        ({"updated_from": 5}, "updated_from must be a datetime with a time zone"),
        ({"updated_before": 5}, "updated_before must be a datetime with a time zone"),
    ],
)
def test_filter_error_message_is_exact(over: dict[str, object], message: str) -> None:
    with pytest.raises(ValueError, match=f"^{re.escape(message)}$"):
        DocumentFilters(**over)  # type: ignore[arg-type]


def test_shortest_filter_text_is_ok() -> None:
    assert DocumentFilters(jurisdiction="P", doc_type="a").doc_type == "a"


def test_updated_range_includes_the_whole_last_day_in_utc():
    assert updated_range(date(2026, 1, 2), date(2026, 1, 3)) == (
        datetime(2026, 1, 2, tzinfo=UTC),
        datetime(2026, 1, 4, tzinfo=UTC),
    )
    assert updated_range(None, None) == (None, None)
    assert updated_range(date(2026, 1, 2), date(2026, 1, 2)) == (
        datetime(2026, 1, 2, tzinfo=UTC),
        datetime(2026, 1, 3, tzinfo=UTC),
    )


@pytest.mark.parametrize(
    ("first", "last"), [(date(2026, 1, 3), date(2026, 1, 2)), (None, date.max)]
)
def test_updated_range_rejects_bad_days(first: date | None, last: date):
    with pytest.raises(ValueError, match="day"):
        updated_range(first, last)

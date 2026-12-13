"""Tests for the Documents page list types and argument check."""

import dataclasses
from datetime import UTC, datetime

import pytest

from core.documents import (
    DocumentPage,
    DocumentSummary,
    check_list_args,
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


def test_allowed_statuses_match_enum() -> None:
    from src.core import documents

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

"""Shared tenant id rule (qdrant-store T1)."""

import pytest

from agents.fetch.document_fetcher import _check_tenant
from agents.fetch.errors import InvalidTenantError
from core.security.tenant import validate_tenant_id


def test_valid_tenant_id() -> None:
    assert validate_tenant_id("tenant-A_1") == "tenant-A_1"


@pytest.mark.parametrize("bad", ["", "a*b", "a" * 65, 5])
def test_invalid_tenant_id(bad: object) -> None:
    with pytest.raises(ValueError, match=r"tenant_id must match \[A-Za-z0-9_-\]\{1,64\}"):
        validate_tenant_id(bad)  # type: ignore[arg-type]


def test_fetch_agent_keeps_its_error() -> None:
    with pytest.raises(InvalidTenantError, match=r"tenant_id must match \[A-Za-z0-9_-\]\{1,64\}"):
        _check_tenant("a*b")
    assert _check_tenant(None) is None

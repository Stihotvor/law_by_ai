"""Rejected-source error and the URL lock key (no database)."""

from __future__ import annotations

import hashlib

from plugins.relational_db.postgres import (
    URL_LOCK_NAMESPACE,
    StoreDocumentNotFoundError,
    StoreDocumentRejectedError,
    _rejected,
    _url_lock_key,
)


def test_rejected_error_is_a_plain_exception_with_the_id_only() -> None:
    err = _rejected("doc-1")

    assert isinstance(err, StoreDocumentRejectedError)
    assert not isinstance(err, LookupError)
    assert not isinstance(err, StoreDocumentNotFoundError)
    assert "doc-1" in str(err)
    assert "http" not in str(err)


def test_lock_key_is_the_signed_int32_of_the_sha256_prefix() -> None:
    norm = "https://example.invalid/a"
    expected = int.from_bytes(hashlib.sha256(norm.encode()).digest()[:4], "big", signed=True)

    assert _url_lock_key(norm) == expected
    assert -(2**31) <= _url_lock_key(norm) < 2**31
    assert -(2**31) <= URL_LOCK_NAMESPACE < 2**31


def test_lock_and_check_leaves_a_non_string_url_to_the_database() -> None:
    from unittest.mock import MagicMock

    from plugins.relational_db.postgres import _lock_url_and_check

    session = MagicMock()

    _lock_url_and_check(session, "doc-1", None)  # type: ignore[arg-type]

    session.execute.assert_not_called()

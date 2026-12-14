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
